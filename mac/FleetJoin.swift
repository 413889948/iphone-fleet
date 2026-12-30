import SwiftUI
import AppKit
import IOKit

// Check for USB attachment changes without storing any USB serial numbers.
func appleUSB() -> Set<UInt64> {
    var items: io_iterator_t = 0
    guard IOServiceGetMatchingServices(kIOMainPortDefault, IOServiceMatching("IOUSBHostDevice"), &items) == KERN_SUCCESS else { return [] }
    defer { IOObjectRelease(items) }
    var result = Set<UInt64>()
    while true {
        let handle = IOIteratorNext(items)
        if handle == 0 { break }
        defer { IOObjectRelease(handle) }
        let vendor = IORegistryEntryCreateCFProperty(handle, "idVendor" as CFString, kCFAllocatorDefault, 0)?.takeRetainedValue()
        var entry: UInt64 = 0
        if (vendor as? NSNumber)?.intValue == 0x05ac && IORegistryEntryGetRegistryEntryID(handle,&entry) == KERN_SUCCESS {
            result.insert(entry)
        }
    }
    return result
}

struct Event: Decodable {
    var handle, request, detail, error, version: String?
    var done, blocked, enrolled, installed, online, failed: Bool?
    var checks: [String]?
    var guide: Int?
}
struct Phone: Identifiable {
    let id: String
    var chosen = false
    var detail: String
    var number = ""
    var checks: [String] = []
    var version = ""
    var guide = 1
    var blocked = false
    var enrolled = false
    var installed = false
    var success = false
    var failed = false
    var permissionKey: String { id + "|" + number }
    init(_ e: Event) {
        id = e.handle ?? ""
        detail = e.detail ?? ""
        number = e.request ?? ""
        checks = e.checks ?? []
        version = e.version ?? ""
        guide = e.guide ?? 1
        blocked = e.blocked == true
        enrolled = e.enrolled == true
        installed = e.installed == true
    }
}
final class Join: ObservableObject {
    @Published var phones: [Phone] = []
    @Published var code = ""
    @Published var accepted = false
    @Published var download = false
    @Published var remember = false
    @Published var autoIDs = UserDefaults.standard.stringArray(forKey:"approvedResumeIDs") ?? [] {
        didSet { UserDefaults.standard.set(autoIDs,forKey:"approvedResumeIDs") }
    }
    @Published var action = ""
    @Published var message = "连接并解锁手机，程序会自动检测。"
    @Published var guide = 0
    var task: Process?
    var busy: Bool { !action.isEmpty }
    var working: Bool { busy && action != "inspect" }
    private var lastUSB: Set<UInt64>?
    private var nextCheck = Date.distantFuture
    private var previous = Set<String>()
    private var results = [Phone]()
    private var scannedAddress = ""
    private var generation = 0
    private var pendingVersion = 0
    private var seenDone = false
    private var usbSettling = false
    private var enableAfter = false
    private var reportedError = false
    private var selection: [String] { phones.filter { $0.chosen }.map { $0.id } }
    var canJoin: Bool {
        guard !busy && validAddress && accepted && !selection.isEmpty else { return false }
        let targets = phones.filter { $0.chosen }
        return !targets.contains(where:{$0.blocked}) && (targets.allSatisfy({$0.enrolled}) || !code.isEmpty)
    }
    var canPrepare: Bool { !busy && !selection.isEmpty && (address.isEmpty || validAddress) }
    var hint: String {
        if !address.isEmpty && !validAddress { return "请填写 IPv4:端口，端口范围 1–65535。" }
        return message
    }
    private static let preference = "lastJoinSite"
    @Published var server: String {
        didSet { if server != oldValue { resetSelection() } }
    }
    init() {
        let saved = UserDefaults.standard.dictionary(forKey: Self.preference)
        let legacy = (saved?["ip"] as? String).map { $0 + ":18868" }
        server = saved?["address"] as? String ?? legacy ?? ""
    }
    private func resetSelection() {
        UserDefaults.standard.removeObject(forKey: Self.preference)
        generation += 1
        nextCheck = Date().addingTimeInterval(0.55)
        phones.removeAll()
        remember = false
        code = ""
        accepted = false
        message = "正在等待检测，请核对服务器地址。"
    }
    var address: String { server.trimmingCharacters(in: .whitespacesAndNewlines) }
    var validAddress: Bool {
        let pair = address.components(separatedBy: ":")
        guard pair.count == 2, let port = UInt16(pair[1]), port > 0, String(port) == pair[1] else { return false }
        let parts = pair[0].components(separatedBy: ".")
        guard parts.count == 4, let first = UInt8(parts[0]), (1...223).contains(first) else { return false }
        return parts.allSatisfy { part in
            guard let value = UInt8(part) else { return false }
            return String(value) == part
        }
    }
    func tick() {
        guard !busy else { return }
        let current = appleUSB()
        if current != lastUSB {
            usbSettling = lastUSB != nil
            lastUSB = current
            nextCheck = Date()
        }
        if nextCheck <= Date() && (address.isEmpty || validAddress) { start("inspect") }
    }
    func start(_ op: String, automatic: [String] = []) {
        guard !busy else { return }
        let inspect = op == "inspect", resume = op == "resume"
        guard validAddress || (address.isEmpty && (inspect || op == "prepare")) else { return }
        if op == "join" && !canJoin { return }
        if op == "prepare" && !canPrepare { return }
        let ids = resume ? automatic : selection
        if resume {
            guard !ids.isEmpty, ids.allSatisfy({ id in
                phones.contains { $0.id == id && $0.installed && !$0.number.isEmpty && !$0.blocked &&
                    autoIDs.contains($0.permissionKey) }
            }) else { return }
        }
        scannedAddress = address
        pendingVersion = generation
        results = []
        seenDone = false
        self.reportedError = false
        enableAfter = op == "join" && remember
        nextCheck = .distantFuture
        let payload: [String:Any] = ["op":op, "consent":op == "prepare" || resume || accepted,
            "address":address,"code":op == "join" ? code : "", "selected":ids,
            "download": !resume && !inspect && download]
        if !inspect {
            message = op == "prepare" ? "仅准备本机环境，不提交云端申请。" :
                (resume ? "正在恢复已授权的设备…" : "请保持连接，留意手机提示并与管理员核对编号。")
            for i in phones.indices where ids.contains(phones[i].id) {
                phones[i].failed = false
                phones[i].success = false
                phones[i].detail = "正在检查…"
            }
        }
        guard var data = try? JSONSerialization.data(withJSONObject: payload) else { return }
        data.append(10)
        let worker = Process(), input = Pipe(), output = Pipe()
        worker.executableURL = Bundle.main.bundleURL.appendingPathComponent("Contents/Resources/JoinAgent/JoinAgent")
        worker.environment = ["HOME": NSHomeDirectory(), "PATH":"/usr/bin:/bin", "LANG":"en_US.UTF-8",
                              "TMPDIR":NSTemporaryDirectory()]
        worker.standardInput = input
        worker.standardOutput = output
        worker.standardError = FileHandle.nullDevice
        do { try worker.run() } catch { message = "启动失败，请检查应用完整性"; return }
        task = worker
        action = op
        try? input.fileHandleForWriting.write(contentsOf: data)
        try? input.fileHandleForWriting.close()
        DispatchQueue.global(qos: .userInitiated).async {
            var buffer = Data()
            var reportedError = false
            while true {
                let chunk = output.fileHandleForReading.availableData
                if chunk.isEmpty { break }
                buffer.append(chunk)
                while let end = buffer.firstIndex(of: 10) {
                    let line = buffer[..<end]
                    let event = try? JSONDecoder().decode(Event.self, from: line)
                    buffer.removeSubrange(...end)
                    guard let event = event else { continue }
                    if event.error != nil { reportedError = true }
                    DispatchQueue.main.async { self.receive(event) }
                }
            }
            worker.waitUntilExit()
            let ok = worker.terminationStatus == 0 && !reportedError
            DispatchQueue.main.async { self.finish(op,ok) }
        }
    }
    private func receive(_ e: Event) {
        guard generation == pendingVersion else { return }
        if let error = e.error { reportedError = true; message = error }
        if e.done == true { seenDone = true }
        guard let id = e.handle, let text = e.detail else { return }
        if action == "inspect" { results.append(Phone(e)); return }
        guard let i = phones.firstIndex(where: { $0.id == id }) else { return }
        phones[i].detail = text
        if let n = e.request, !n.isEmpty { phones[i].number = n; phones[i].enrolled = true }
        phones[i].failed = e.failed == true
        if e.online == true {
            phones[i].installed = true
            phones[i].success = true
            phones[i].checks = Self.items.map { $0.0 }
            let permission = phones[i].permissionKey
            if enableAfter && !phones[i].number.isEmpty && !autoIDs.contains(permission) {
                autoIDs.append(permission)
            }
        }
    }
    static let items = [("trust","信任",1), ("ios","系统",1), ("developer","开发者",2),
                        ("app","AScript",0), ("image","镜像",3), ("service","服务",3), ("agent","Agent",3)]
    private func finish(_ op: String,_ ok: Bool) {
        action = ""
        guard generation == pendingVersion else { return }
        guard ok && seenDone else {
            if !reportedError { message = "操作未完成，请检查设备和网络后重新检测。" }
            return
        }
        if op == "inspect" {
            let ids = Set(results.map { $0.id })
            let arrivals = ids.subtracting(previous)
            previous = ids
            let old = phones
            phones = results.map { item in
                var p = item
                if let before = old.first(where:{$0.id == item.id}) {
                    p.chosen = before.chosen
                }
                return p
            }
            if Set(old.map { $0.id }) != ids { accepted = false; remember = false }
            if validAddress { UserDefaults.standard.set(["address":scannedAddress],forKey:Self.preference) }
            message = phones.isEmpty ? "请用数据线连接并解锁 iPhone。" : "点击检查项查看教程。灰色表示待确认或待准备。"
            if phones.contains(where:{ !$0.blocked && $0.checks.count < 8 }) {
                nextCheck = Date().addingTimeInterval(9)
            }
            if usbSettling {
                usbSettling = false
                nextCheck = Date().addingTimeInterval(3)
            }
            let resume = phones.filter { arrivals.contains($0.id) && autoIDs.contains($0.permissionKey) && $0.installed && !$0.blocked }.map{$0.id}
            if !resume.isEmpty && validAddress { start("resume",automatic:resume) }
        } else {
            nextCheck = .distantFuture
            if op == "join" { code = ""; accepted = false; remember = false }
            if op == "prepare" && !phones.contains(where:{$0.chosen && $0.failed}) {
                message = "本机激活完成，未提交云端申请。"
                nextCheck = Date().addingTimeInterval(2)
            } else {
                message = "本轮已结束，请核对每台设备的结果。"
            }
        }
    }
}

struct DeviceRow: View {
    @Binding var phone: Phone
    @Binding var guide: Int
    let automatic: Bool
    var body: some View {
        VStack(alignment:.leading,spacing:9) {
            HStack {
                Toggle(isOn:$phone.chosen) {
                    Text("USB · " + phone.id).font(.system(.body,design:.monospaced).bold())
                }
                if !phone.version.isEmpty { Text("iOS " + phone.version).foregroundStyle(.secondary) }
                Spacer()
                if automatic { Image(systemName:"arrow.clockwise.circle.fill").foregroundStyle(.blue).help("已允许插线恢复") }
                Button("步骤 \(phone.guide + 1)  ↗") { guide = phone.guide }.buttonStyle(.link)
            }
            HStack(spacing:10) {
                ForEach(Join.items,id:\.0) { key,name,page in
                    let passed = phone.checks.contains(key)
                    Button { guide = page } label: {
                        HStack(spacing:3) {
                            Image(systemName:passed ? "checkmark.circle.fill" : "circle.dotted")
                                .foregroundColor(passed ? .green : .secondary)
                            Text(name).font(.callout)
                        }
                    }.buttonStyle(.plain).help(name + (passed ? "已通过，查看教程" : "待确认，查看教程"))
                }
            }
            Text(phone.detail).font(.callout).foregroundColor(phone.success ? .green :
                (phone.failed || phone.blocked ? .orange : .secondary)).fixedSize(horizontal:false,vertical:true)
            if !phone.number.isEmpty {
                Text("申请编号  " + phone.number).font(.system(.callout,design:.monospaced))
                    .foregroundStyle(.blue).textSelection(.enabled)
            }
        }.padding(12).frame(maxWidth:.infinity,alignment:.leading)
            .background(Color(nsColor:.controlBackgroundColor),in:RoundedRectangle(cornerRadius:12))
            .overlay(RoundedRectangle(cornerRadius:12).stroke(phone.chosen ? Color.blue : Color.secondary.opacity(0.15)))
    }
}

struct JoinView: View {
    @StateObject private var model = Join()
    private let ticker = Timer.publish(every:1.5,on:.main,in:.common).autoconnect()
    private var header: some View {
        HStack(spacing:12) {
            Image(systemName:"cable.connector").font(.system(size:24,weight:.medium))
                .foregroundStyle(.white).frame(width:44,height:44)
                .background(LinearGradient(colors:[.teal,.blue],startPoint:.topLeading,endPoint:.bottomTrailing),
                            in: RoundedRectangle(cornerRadius:12))
            VStack(alignment:.leading,spacing:3) {
                Text("Fleet Join").font(.title.bold())
                Text("设备接入助手   ·   1.3   ·   iOS 16.7.x").foregroundStyle(.secondary)
            }
            Spacer()
            if model.busy { ProgressView().controlSize(.small) }
            Button { model.start("inspect") } label: { Label("重新检测",systemImage:"arrow.clockwise") }
                .disabled(model.busy || (!model.validAddress && !model.address.isEmpty))
        }
    }
    private var addressPanel: some View {
        VStack(alignment:.leading, spacing:10) {
            HStack {
                Text("服务器地址").font(.headline).frame(width:76,alignment:.leading)
                TextField("IPv4:端口，例如 192.0.2.10:18868", text:$model.server)
                    .accessibilityLabel("服务器地址 IP 和端口")
                    .onSubmit { model.start("inspect") }
            }
            HStack {
                Text("邀请码").font(.headline).frame(width:76,alignment:.leading)
                SecureField("首次申请填写，恢复时留空",text:$model.code)
            }
            Text("邀请码由管理员生成，每台占一个名额。管理员逐台审核后方可接入。")
                .font(.callout).foregroundStyle(.secondary)
        }.textFieldStyle(.roundedBorder).controlSize(.large).disabled(model.working)
    }
    private var devicePanel: some View {
        VStack(alignment:.leading,spacing:9) {
            HStack {
                Text("USB 设备  ·  \(model.phones.count)").font(.headline)
                Spacer()
                Button("全选") {
                    for i in model.phones.indices { model.phones[i].chosen = !model.phones[i].blocked }
                }.buttonStyle(.link).disabled(model.busy || model.phones.isEmpty)
            }
            ScrollView {
                VStack(spacing:8) {
                    if model.phones.isEmpty {
                        VStack(spacing:10) {
                            Image(systemName:"iphone").font(.largeTitle)
                            Text(model.action == "inspect" ? "正在检查 USB 设备…" : "连接并解锁 iPhone，按提示信任这台 Mac")
                        }.foregroundStyle(.secondary).frame(maxWidth:.infinity,minHeight:110)
                    }
                    ForEach($model.phones) { $phone in
                        DeviceRow(phone:$phone,guide:$model.guide,automatic:model.autoIDs.contains(phone.permissionKey))
                            .disabled(model.working)
                    }
                }.padding(1)
            }.frame(minHeight:133)
            Text(model.hint).font(.callout).foregroundColor(!model.address.isEmpty && !model.validAddress ? .orange : .secondary)
                .fixedSize(horizontal:false,vertical:true)
        }
    }
    private var actions: some View {
        VStack(alignment:.leading,spacing:10) {
            Toggle("缺少镜像时，允许从 GitHub 下载并校验 iOS 16.7 开发者镜像",isOn:$model.download)
            HStack {
                Toggle("本次接入成功后，允许这些设备下次插线自动恢复",isOn:$model.remember)
                Spacer()
                if !model.autoIDs.isEmpty {
                    Button("清除自动恢复 (\(model.autoIDs.count))") { model.autoIDs = []; model.remember = false }.buttonStyle(.link)
                }
            }
            Toggle("机主已同意云端管理员及其授权的 AI 查看并操作所选手机",isOn:$model.accepted)
            Text("接入将提交机型、系统版本和设备摘要。请核对申请编号。退出 Mac 应用不会停止云控，请在手机 AScript 中停止工程。")
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            HStack {
                Button("仅激活") { model.start("prepare") }.disabled(!model.canPrepare)
                    .help("仅在本机检查、准备镜像并激活 Agent。不申请、不上传、不替换工程。")
                Spacer()
                Button("一键激活并接入") { model.start("join") }
                    .buttonStyle(.borderedProminent).disabled(!model.canJoin)
            }.controlSize(.large)
        }.disabled(model.working)
    }
    var body: some View {
        HStack(spacing:0) {
            JoinGuide(index:$model.guide)
            Divider()
            VStack(alignment:.leading,spacing:14) {
                header
                Divider()
                addressPanel
                devicePanel
                Divider()
                actions
            }.padding(22).frame(minWidth:570)
        }.frame(minHeight:645)
        .onAppear { model.tick() }
        .onReceive(ticker) { _ in model.tick() }
        .onReceive(NotificationCenter.default.publisher(for:NSApplication.willTerminateNotification)) { _ in
            if let t=model.task, t.isRunning { t.terminate() }
        }
    }
}
final class Delegate: NSObject, NSApplicationDelegate {
    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication) -> Bool { true }
}
@main
struct FleetJoin: App {
    @NSApplicationDelegateAdaptor(Delegate.self) var delegate
    var body: some Scene {
        Window("Fleet 设备接入 1.3",id:"join") { JoinView() }
            .defaultSize(width:924,height:675).windowResizability(.contentMinSize)
    }
}
