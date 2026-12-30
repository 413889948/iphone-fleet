import SwiftUI
import AppKit

struct Event: Decodable {
    var handle: String?
    var request: String?
    var detail: String?
    var error: String?
    var done: Bool?
}
struct Phone: Identifiable {
    let id: String
    var chosen = false
    var detail: String
    var number = ""
}
final class Join: ObservableObject {
    @Published var phones: [Phone] = []
    @Published var code = ""
    @Published var accepted = false
    @Published var download = false
    @Published var busy = false
    @Published var message = "请输入服务端 IP，然后点击「识别设备」。"
    var task: Process?
    private static let preference = "lastJoinSite"
    @Published var server: String {
        didSet {
            if server != oldValue {
                certificate = ""
                resetSelection()
            }
        }
    }
    @Published var certificate: String {
        didSet { if certificate != oldValue { resetSelection() } }
    }
    init() {
        let saved = UserDefaults.standard.dictionary(forKey: Self.preference)
        server = saved?["ip"] as? String ?? ""
        certificate = saved?["cert_host"] as? String ?? ""
    }
    private func resetSelection() {
        UserDefaults.standard.removeObject(forKey: Self.preference)
        phones.removeAll()
        code = ""
        accepted = false
        message = "请核对服务器地址，然后点击「识别设备」。"
    }
    var ip: String { server.trimmingCharacters(in: .whitespacesAndNewlines) }
    var host: String { certificate.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() }
    var validIP: Bool {
        let parts = ip.components(separatedBy: ".")
        guard parts.count == 4, let first = UInt8(parts[0]), (1...223).contains(first) else { return false }
        return parts.allSatisfy { part in
            guard let value = UInt8(part) else { return false }
            return String(value) == part
        }
    }
    var validHost: Bool {
        if host.isEmpty { return true }
        let labels = host.components(separatedBy: ".")
        guard labels.count > 1, host.count <= 253, let last = labels.last,
              !last.allSatisfy({ $0.isNumber }) else { return false }
        return labels.allSatisfy {
            $0.range(of: #"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$"#, options: .regularExpression) != nil
        }
    }
    var canScan: Bool { !busy && validIP && validHost }
    var hint: String {
        if !ip.isEmpty && !validIP { return "请填写完整的 IPv4 地址，不含协议、端口或路径。" }
        if !validHost { return "证书域名格式有误，请检查高级设置。" }
        return message
    }
    func start(scan: Bool) {
        guard canScan else { return }
        if scan {
            phones.removeAll()
            accepted = false
            UserDefaults.standard.set(["ip":ip, "cert_host":host], forKey:Self.preference)
        }
        let ids = phones.filter { $0.chosen }.map { $0.id }
        let payload: [String:Any] = ["op":scan ? "scan" : "join", "consent":accepted,
            "ip":ip, "cert_host":host,
            "code":scan ? "" : code, "selected":ids, "download":download]
        guard var data = try? JSONSerialization.data(withJSONObject: payload) else { return }
        data.append(10)
        let worker = Process(), input = Pipe(), output = Pipe()
        worker.executableURL = Bundle.main.bundleURL.appendingPathComponent("Contents/Resources/JoinAgent/JoinAgent")
        worker.environment = ["HOME": NSHomeDirectory(), "PATH":"/usr/bin:/bin", "LANG":"en_US.UTF-8",
                              "TMPDIR":NSTemporaryDirectory()]
        worker.standardInput = input
        worker.standardOutput = output
        worker.standardError = FileHandle.nullDevice
        message = scan ? "正在识别 USB 设备…" : "正在逐台处理，请保持连接并留意手机提示。"
        do { try worker.run() } catch { message = "启动失败，请检查应用完整性"; return }
        task = worker
        busy = true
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
                    DispatchQueue.main.async {
                        if let error = event.error { self.message = error }
                        if let id = event.handle, let text = event.detail {
                            if let index = self.phones.firstIndex(where: { $0.id == id }) {
                                self.phones[index].detail = text
                                if let number = event.request { self.phones[index].number = number }
                            } else { self.phones.append(Phone(id:id,detail:text)) }
                        }
                        if event.done == true {
                            if scan {
                                self.message = self.phones.isEmpty ? "未发现设备，请用数据线连接 iPhone 后重新识别。" : "请勾选要接入或恢复的设备。"
                            } else {
                                self.message = "本轮已结束，请逐台核对结果。"
                                self.code = ""
                            }
                        }
                    }
                }
            }
            worker.waitUntilExit()
            let failed = worker.terminationStatus != 0 && !reportedError
            DispatchQueue.main.async {
                if failed { self.message = "服务未完成，请检查设备和网络后重新识别。" }
                self.busy = false
                self.task = nil
            }
        }
    }
}

struct JoinView: View {
    @StateObject private var model = Join()
    @State private var advanced = false
    private var addressPanel: some View {
        VStack(alignment:.leading, spacing:10) {
            HStack {
                Text("服务端 IP").font(.headline).frame(width:76,alignment:.leading)
                TextField("请输入服务器 IPv4 地址", text:$model.server)
                    .accessibilityLabel("服务端 IP")
                    .onSubmit { model.start(scan:true) }
                Button("识别设备") { model.start(scan:true) }.disabled(!model.canScan)
            }
            DisclosureGroup("高级设置" + (!advanced && !model.host.isEmpty ? " · 已指定证书域名" : ""), isExpanded:$advanced) {
                HStack {
                    Text("443 证书域名")
                    TextField("可选，留空时用服务端 IP 验证", text:$model.certificate)
                        .accessibilityLabel("443 证书域名")
                        .onSubmit { model.start(scan:true) }
                }.padding(.top,4)
            }.foregroundStyle(.secondary)
            HStack {
                Text("邀请码").font(.headline).frame(width:76,alignment:.leading)
                SecureField("首次申请填写，恢复时留空",text:$model.code)
            }
        }.textFieldStyle(.roundedBorder).controlSize(.large).disabled(model.busy)
    }
    private var listPanel: some View {
            ScrollView {
                VStack(spacing:8) {
                    if model.phones.isEmpty {
                        VStack(spacing:10) {
                            Image(systemName:"iphone").font(.system(size:30))
                            Text("连接并解锁 iPhone，按提示信任这台 Mac")
                        }.foregroundStyle(.secondary).frame(maxWidth:.infinity,minHeight:135)
                    }
                    ForEach(model.phones.indices, id: \.self) { i in
                        let item = model.phones[i]
                        HStack {
                            Toggle("",isOn:$model.phones[i].chosen).labelsHidden().disabled(model.busy)
                            VStack(alignment:.leading,spacing:5) {
                                Text("USB · " + item.id).font(.system(.body,design:.monospaced).bold())
                                Text(item.detail).foregroundColor(item.detail.contains("可拔线") ? Color.green : Color.secondary)
                            }
                            Spacer()
                            if !item.number.isEmpty {
                                Text(item.number).font(.system(.caption,design:.monospaced))
                                    .foregroundStyle(.blue).textSelection(.enabled)
                            }
                        }.padding(12).background(.background,in:RoundedRectangle(cornerRadius:10))
                    }
                }
            }.frame(minHeight:150)
    }
    var body: some View {
        VStack(alignment:.leading, spacing:14) {
            HStack(spacing:12) {
                Image(systemName:"cable.connector").font(.system(size:27,weight:.medium))
                    .foregroundStyle(.white).frame(width:48,height:48)
                    .background(LinearGradient(colors:[.teal,.blue],startPoint:.topLeading,endPoint:.bottomTrailing),
                                in: RoundedRectangle(cornerRadius:13))
                VStack(alignment:.leading,spacing:4) {
                    Text("Fleet Join").font(.title.bold())
                    Text("设备接入助手   ·   1.1").foregroundStyle(.secondary)
                }
                Spacer()
            }
            Divider()
            addressPanel
            HStack {
                Text("USB 设备  ·  \(model.phones.count)").font(.headline)
                Spacer()
                if model.busy { ProgressView().controlSize(.small) }
                Button("全选") {
                    for i in model.phones.indices { model.phones[i].chosen = true }
                }.buttonStyle(.link).disabled(model.busy || model.phones.isEmpty)
            }
            listPanel
            Text(model.hint).font(.callout).foregroundColor((!model.ip.isEmpty && !model.validIP) || !model.validHost ? .orange : .secondary)
            Divider()
            Toggle("缺少镜像时允许从 GitHub 下载 iOS 16.7 开发者镜像并校验",isOn:$model.download)
            Toggle("我已获得机主同意，允许云端管理员和其授权的 AI 查看并操作所选手机。",isOn:$model.accepted)
            Text("将提交机型、系统版本和设备摘要。审核前请与管理员核对编号。退出本程序不会停止云控，断开请在手机 AScript 中停止工程。")
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            HStack {
                Text("需先安装 AScript  ·  iOS 16.7.x").font(.caption)
                Spacer()
                Button("申请接入或恢复所选设备") { model.start(scan:false) }
                    .controlSize(.large).buttonStyle(.borderedProminent)
                    .disabled(!model.canScan || !model.accepted || !model.phones.contains(where:{$0.chosen}))
            }
        }.padding(24).frame(minWidth:600,minHeight:650)
        .onAppear { if model.canScan { model.start(scan:true) } }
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
        Window("Fleet 设备接入 1.1",id:"join") { JoinView() }
            .defaultSize(width:650,height:710).windowResizability(.contentMinSize)
    }
}
