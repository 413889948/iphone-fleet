import SwiftUI
import CoreImage

enum InstallPage {
    static let url = URL(string:"https://ios.ascript.cn/app.html")!
    static let qr: NSImage? = {
        guard let filter = CIFilter(name:"CIQRCodeGenerator") else { return nil }
        filter.setValue(Data(url.absoluteString.utf8),forKey:"inputMessage")
        filter.setValue("M",forKey:"inputCorrectionLevel")
        guard let output = filter.outputImage else { return nil }
        let large = output.transformed(by:CGAffineTransform(scaleX:10,y:10))
        guard let cg = CIContext().createCGImage(large,from:large.extent) else { return nil }
        return NSImage(cgImage:cg,size:large.extent.size)
    }()
}

struct Lesson {
    let title: String
    let icon: String
    let screen: String
    let rows: [String]
    let steps: [String]
    static let all = [
        Lesson(title:"安装 AScript",icon:"qrcode",screen:"",rows:[],steps:[
            "用 iPhone 相机扫码，在 Safari 核对 ios.ascript.cn，按官网提示安装。",
            "企业版请到「设置 → 通用 → VPN 与设备管理」，仅在确认来源和使用资格后信任对应开发者。",
            "打开 AScript。已能正常打开可跳过，无需重装。"]),
        Lesson(title:"连接并信任 Mac",icon:"cable.connector",screen:"信任此电脑？",rows:["保持解锁","信任","输入锁屏密码"],steps:[
            "用支持数据传输的 USB 线连接。若 Mac 提示允许配件连接，请确认设备。",
            "点「仅激活」或「一键激活并接入」可发起配对。按提示在手机上确认信任，密码只在手机上输入。",
            "没有弹窗时在 Finder 选择这台手机，点「信任」。已配对可跳过。"]),
        Lesson(title:"开启开发者模式",icon:"hammer",screen:"隐私与安全性",rows:["开发者模式","重新启动","解锁后确认开启"],steps:[
            "打开「设置 → 隐私与安全性 → 开发者模式」。若无此入口，先配对并用 Xcode 识别设备。",
            "了解安全性降低的风险后，由机主打开开关并确认重启。解锁后再次确认开启。",
            "确认 VPN 和网络已恢复，重新检测。已开启无需重启。"]),
        Lesson(title:"激活 Agent",icon:"bolt",screen:"AScript",rows:["设备服务","Agent 模式","Automation Running"],steps:[
            "在可信网络打开 AScript，选 Agent 模式、启用设备服务。按需允许本地网络，不将 9096 暴露到公网。",
            "勾选允许下载可补齐缺失的开发者镜像。点「仅激活」或直接一键接入。",
            "如有 XCTest 提示，由机主在手机上确认。等待 Agent 就绪。无需蓝牙或关闭 VPN。"]),
        Lesson(title:"申请与审核",icon:"checkmark.shield",screen:"Fleet Join",rows:["服务器地址 + 邀请码","核对申请编号","已收到真机回执"],steps:[
            "从管理员获取 IP:端口 和邀请码。选择已获许可的设备，阅读授权说明后点「一键激活并接入」。",
            "请与管理员逐台核对申请编号。审核通过后自动写入并启动专属工程，保持 USB 连接。",
            "收到真机回执后再拔线。保持联网和工程运行，不要划掉 AScript。"]),
        Lesson(title:"恢复与退出",icon:"arrow.clockwise",screen:"日常使用",rows:["重启后插线解锁","恢复原工程","停止并撤销"],steps:[
            "重启后在同一 Mac 账号使用原地址，接线、解锁并恢复，无需邀请码。自动恢复仅限本机明确授权的设备。",
            "需要常亮时，机主可选「设置 → 显示与亮度 → 自动锁定 → 永不」。注意耗电和他人接触风险。",
            "退出 Mac 应用不会停止云控。请清除自动恢复授权，在 AScript 停止工程，并请管理员撤销设备。"])
    ]
}

struct JoinGuide: View {
    @Binding var index: Int
    private var lesson: Lesson { Lesson.all[index] }
    private var illustration: some View {
        VStack(spacing:9) {
            if index == 0 {
                if let code = InstallPage.qr {
                    Image(nsImage:code).interpolation(.none).resizable().frame(width:143,height:143)
                        .padding(22).background(Color.white,in:RoundedRectangle(cornerRadius:14))
                        .accessibilityLabel("AScript 官方安装二维码")
                }
                Link("ios.ascript.cn  ↗",destination:InstallPage.url).font(.callout)
            } else {
                VStack(spacing:9) {
                    Capsule().fill(.secondary.opacity(0.4)).frame(width:44,height:5)
                    Image(systemName:lesson.icon).font(.title).foregroundStyle(.blue)
                    Text(lesson.screen).bold()
                    ForEach(Array(lesson.rows.enumerated()),id:\.offset) { n,line in
                        HStack {
                            Image(systemName:n == 1 ? "hand.tap.fill" : "checkmark.circle")
                            Text(line).font(.callout)
                            Spacer()
                            if index == 2 && n == 0 {
                                Capsule().fill(.green).frame(width:25,height:14)
                                    .overlay(alignment:.trailing) { Circle().fill(.white).frame(width:12).padding(1) }
                            }
                        }.padding(6).foregroundColor(n == 1 ? .white : .primary)
                            .background(n == 1 ? Color.blue : Color.secondary.opacity(0.08),in:RoundedRectangle(cornerRadius:7))
                    }
                }.padding(11).frame(width:200).background(.background,in:RoundedRectangle(cornerRadius:22))
                    .overlay(RoundedRectangle(cornerRadius:22).stroke(Color.secondary.opacity(0.45),lineWidth:3))
                Text("操作示意 · 未读取手机画面").font(.caption).foregroundStyle(.secondary)
            }
        }.frame(maxWidth:.infinity,minHeight:221)
    }
    var body: some View {
        VStack(alignment:.leading,spacing:14) {
            HStack {
                Label("首次接入向导",systemImage:"book").font(.headline)
                Spacer()
                Text("\(index + 1) / 6").monospacedDigit().foregroundStyle(.secondary)
            }
            HStack(spacing:5) {
                ForEach(Lesson.all.indices,id:\.self) { n in
                    Capsule().fill(n <= index ? Color.blue : Color.secondary.opacity(0.2)).frame(height:4)
                }
            }
            Menu {
                ForEach(Lesson.all.indices,id:\.self) { i in
                    Button("\(i+1)   " + Lesson.all[i].title) { index=i }
                }
            } label: {
                Text(lesson.title).font(.title2.bold())
            }.menuStyle(.borderlessButton).fixedSize()
            ScrollView {
                VStack(alignment:.leading,spacing:14) {
                    illustration
                    ForEach(Array(lesson.steps.enumerated()),id:\.offset) { n,line in
                        HStack(alignment:.top,spacing:9) {
                            Text("\(n+1)").bold().font(.caption).foregroundStyle(.blue)
                                .frame(width:19,height:19).background(.blue.opacity(0.12),in:Circle())
                            Text(line).lineSpacing(3).fixedSize(horizontal:false,vertical:true)
                        }
                    }
                    if index == 0 {
                        Link("查看官方安装说明 ↗",destination:URL(string:"https://www.ascript.cn/docs/ios/download/app/")!)
                    } else if index == 2 || index == 3 {
                        Link("查看官方激活图解 ↗",destination:URL(string:"https://www.ascript.cn/docs/ios/download/wda-mode/")!)
                    }
                }.padding(.bottom,4)
            }.id(index)
            HStack {
                Button("上一步") { index -= 1 }.disabled(index == 0)
                Spacer()
                Button(index == 5 ? "返回首页" : "下一步  ›") { index = (index + 1) % 6 }
            }.controlSize(.large)
        }.padding(20).frame(width:304).background(Color.blue.opacity(0.045))
    }
}
