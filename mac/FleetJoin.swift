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
    @Published var message = ""
    var task: Process?
    var server: String {
        guard let url = Bundle.main.url(forResource: "endpoint", withExtension: "json"),
              let bytes = try? Data(contentsOf: url),
              let site = try? JSONDecoder().decode([String:String].self, from: bytes)
        else { return "配置缺失" }
        return site["ip"] ?? ""
    }
    func start(scan: Bool) {
        guard !busy else { return }
        if scan { phones.removeAll(); accepted = false }
        let ids = phones.filter { $0.chosen }.map { $0.id }
        let payload: [String:Any] = ["op":scan ? "scan" : "join", "consent":accepted,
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
            while true {
                let chunk = output.fileHandleForReading.availableData
                if chunk.isEmpty { break }
                buffer.append(chunk)
                while let end = buffer.firstIndex(of: 10) {
                    let line = buffer[..<end]
                    let event = try? JSONDecoder().decode(Event.self, from: line)
                    buffer.removeSubrange(...end)
                    guard let event = event else { continue }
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
            DispatchQueue.main.async {
                if worker.terminationStatus != 0 { self.message = "服务未完成，请检查设备和网络后重新识别。" }
                self.busy = false
                self.task = nil
            }
        }
    }
}

struct JoinView: View {
    @StateObject private var model = Join()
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
                    Text("设备接入助手   ·   服务端  " + model.server).foregroundStyle(.secondary)
                }
                Spacer()
                Button("重新识别") { model.start(scan:true) }.disabled(model.busy)
            }
            Divider()
            HStack {
                Text("邀请码").font(.headline)
                SecureField("首次申请填写，恢复时留空",text:$model.code).textFieldStyle(.roundedBorder)
                    .controlSize(.large).disabled(model.busy)
            }
            HStack {
                Text("USB 设备  ·  \(model.phones.count)").font(.headline)
                Spacer()
                if model.busy { ProgressView().controlSize(.small) }
                Button("全选") {
                    for i in model.phones.indices { model.phones[i].chosen = true }
                }.buttonStyle(.link).disabled(model.busy || model.phones.isEmpty)
            }
            listPanel
            Text(model.message).font(.callout).foregroundStyle(.secondary)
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
                    .disabled(model.busy || !model.accepted || !model.phones.contains(where:{$0.chosen}))
            }
        }.padding(24).frame(minWidth:600,minHeight:570)
        .onAppear { model.start(scan:true) }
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
        Window("Fleet 设备接入",id:"join") { JoinView() }
            .defaultSize(width:650,height:620).windowResizability(.contentMinSize)
    }
}
