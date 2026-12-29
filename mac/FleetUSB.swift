import SwiftUI
import AppKit

struct Phone: Decodable {
    let name: String
    let state: String
    let detail: String

    var tone: Color {
        switch state {
        case "ok": return .green
        case "working": return .blue
        case "help": return .orange
        default: return .secondary
        }
    }

    var symbol: String {
        switch state {
        case "ok": return "checkmark.circle.fill"
        case "working": return "arrow.triangle.2.circlepath"
        case "help": return "exclamationmark.triangle.fill"
        default: return "minus.circle"
        }
    }
}

final class Monitor: ObservableObject {
    @Published var phones: [Phone] = []
    @Published var status = "正在启动"
    @Published var ready = false
    private var process: Process?
    private var input: Pipe?

    func start() {
        guard process == nil else { return }
        status = "正在启动"
        phones = []
        guard let url = Bundle.main.url(forResource: "runtime", withExtension: "json"),
              let data = try? Data(contentsOf: url),
              let config = try? JSONDecoder().decode([String: String].self, from: data),
              let python = config["python"], let root = config["root"] else {
            status = "请重新构建应用"
            return
        }
        let proc = Process(), output = Pipe(), commands = Pipe()
        proc.executableURL = URL(fileURLWithPath: python)
        proc.currentDirectoryURL = URL(fileURLWithPath: root)
        proc.arguments = ["-B", "-u", root + "/fleet_usb.py", "watch"]
        proc.environment = [
            "HOME": NSHomeDirectory(), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "PYTHONPATH": config["modules"] ?? "", "PYTHONNOUSERSITE": "1",
            "PYTHONUTF8": "1", "TMPDIR": NSTemporaryDirectory()
        ]
        proc.standardError = FileHandle.nullDevice
        proc.standardInput = commands
        proc.standardOutput = output
        do { try proc.run() } catch {
            status = "请检查 Python 和项目位置"
            return
        }
        process = proc
        input = commands
        DispatchQueue.global(qos: .userInitiated).async {
            var buffer = Data()
            let file = output.fileHandleForReading
            while true {
                let part = file.availableData
                if part.isEmpty { break }
                buffer.append(part)
                while let end = buffer.firstIndex(of: 10) {
                    let line = buffer[..<end]
                    let rows = try? JSONDecoder().decode([Phone].self, from: line)
                    buffer.removeSubrange(...end)
                    guard let rows = rows else { continue }
                    DispatchQueue.main.async {
                        self.phones = rows
                        self.ready = true
                        self.status = "正在监听 USB"
                    }
                }
            }
            proc.waitUntilExit()
            DispatchQueue.main.async {
                self.process = nil
                self.input = nil
                self.ready = false
                self.status = "已停止，请检查磁盘和依赖"
            }
        }
    }

    func retry() {
        if process == nil { start() }
        else if ready { try? input?.fileHandleForWriting.write(contentsOf: Data("retry\n".utf8)) }
    }

    func stop() {
        try? input?.fileHandleForWriting.close()
        if let proc = process, proc.isRunning { proc.terminate() }
    }
}

struct Panel: View {
    @ObservedObject var model: Monitor
    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack(spacing: 14) {
                Image(systemName: "iphone.gen3.radiowaves.left.and.right")
                    .font(.system(size: 26)).foregroundStyle(.white)
                    .frame(width: 54, height: 54)
                    .background(LinearGradient(colors: [.teal, .blue], startPoint: .topLeading,
                                               endPoint: .bottomTrailing), in: RoundedRectangle(cornerRadius: 14))
                VStack(alignment: .leading, spacing: 5) {
                    Text("Fleet USB").font(.title.bold())
                    HStack(spacing: 6) {
                        Circle().fill(model.ready ? .green : .orange).frame(width: 7, height: 7)
                        Text(model.status).font(.callout).foregroundStyle(.secondary)
                    }
                }
                Spacer()
                Button(action: model.retry) {
                    Label(model.ready ? "重新检查" : "重新启动", systemImage: "arrow.clockwise")
                }.controlSize(.large).disabled(!model.ready && model.status == "正在启动")
            }
            HStack {
                Text("已连接  \(model.phones.count)").font(.headline)
                Spacer()
                Text("本次验证通过  \(model.phones.filter { $0.state == "ok" }.count)")
                    .foregroundStyle(.secondary)
            }
            ScrollView {
                if model.phones.isEmpty {
                    VStack(spacing: 10) {
                        Image(systemName: "cable.connector").font(.system(size: 34)).foregroundStyle(.secondary)
                        Text(model.ready ? "用数据线连接并解锁 iPhone" : model.status).font(.headline)
                        Text("仅自动恢复已登记的设备").foregroundStyle(.secondary)
                    }.frame(maxWidth: .infinity, minHeight: 190)
                }
                VStack(spacing: 8) {
                    ForEach(model.phones.indices, id: \.self) { index in
                        let row = model.phones[index]
                        HStack(spacing: 12) {
                            Image(systemName: row.symbol).font(.title2).foregroundStyle(row.tone)
                            VStack(alignment: .leading, spacing: 5) {
                                Text(row.name).font(.headline)
                                Text(row.detail).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                            }
                            Spacer()
                            if row.state == "working" { ProgressView().controlSize(.small) }
                        }.padding(15).background(.background, in: RoundedRectangle(cornerRadius: 12))
                    }
                }
            }.frame(minHeight: 200)
            Divider()
            Label("验证通过后可拔线。关闭窗口停止监听，已运行的手机工程会保留。", systemImage: "info.circle")
                .font(.callout).foregroundStyle(.secondary)
        }.padding(24).frame(minWidth: 550, minHeight: 410)
        .onAppear { model.start() }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.willTerminateNotification)) { _ in
            model.stop()
        }
    }
}

final class Delegate: NSObject, NSApplicationDelegate {
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.activate(ignoringOtherApps: true)
    }
}

@main
struct FleetUSB: App {
    @NSApplicationDelegateAdaptor(Delegate.self) var delegate
    @StateObject var monitor = Monitor()
    var body: some Scene {
        Window("USB 云控恢复", id: "main") { Panel(model: monitor) }
            .defaultSize(width: 600, height: 450)
            .windowResizability(.contentMinSize)
    }
}
