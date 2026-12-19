import AppKit
import CoreImage

extension Hifjord {
  func phoneMenu() {
    let m=submenu("Phone remote","iphone")
    if remote != nil {
      option(m,"Show QR code",#selector(showQR),"",false)
      option(m,"Stop sharing",#selector(stopSharing),"",false)
    } else {
      let ips=lanAddresses()
      if ips.isEmpty {m.addItem(withTitle:"Connect to a private LAN",action:nil,keyEquivalent:"")}
      for ip in ips {option(m,"Start on "+ip,#selector(startSharing(_:)),ip,false)}
    }
    m.addItem(.separator())
    option(m,"Raspberry Pi and ESP32 versions…",#selector(openLite),"",false)
  }
  @objc func openLite(){NSWorkspace.shared.open(URL(string:"https://github.com/williamsaether/Hifjord/releases")!)}
  @objc func stopSharing(){
    qrWindow?.close();qrWindow=nil
    remote?.stop();remote=nil
    message="Phone remote off"
  }
  @objc func startSharing(_ sender:NSMenuItem){
    guard let ip=sender.representedObject as? String,lanAddresses().contains(ip) else{return}
    let alert=NSAlert()
    alert.messageText="Share controls on your home network?"
    alert.informativeText="Use only on trusted Wi-Fi. The QR link lets anyone who has it see track details and control playback, volume and receiver power. The connection uses local HTTP without encryption. Stop sharing to revoke it."
    alert.addButton(withTitle:"Start sharing");alert.addButton(withTitle:"Cancel")
    NSApp.activate(ignoringOtherApps:true)
    guard alert.runModal() == .alertFirstButtonReturn else{return}
    do{
      let server=try Remote(ip:ip)
      remote=server
      server.handle={ [weak self] button in self?.respond(button) ?? Data() }
      server.ready={ [weak self] url in
        guard let self else{return}
        if url != nil {self.showQR()}else{self.stopSharing();self.message="Cannot start local remote"}
      }
      server.start()
    }catch{message="Cannot start local remote"}
  }
  @objc func showQR(){
    guard let link=remote?.url, let filter=CIFilter(name:"CIQRCodeGenerator") else{return}
    filter.setValue(Data(link.utf8),forKey:"inputMessage")
    filter.setValue("M",forKey:"inputCorrectionLevel")
    guard let code=filter.outputImage?.transformed(by:CGAffineTransform(scaleX:8,y:8)),
          let cg=CIContext().createCGImage(code,from:code.extent) else{return}
    qrWindow?.close()
    let panel=NSWindow(contentRect:NSRect(x:0,y:0,width:370,height:440),styleMask:[.titled,.closable],backing:.buffered,defer:false)
    panel.isReleasedWhenClosed=false;panel.title="Hifjord · Phone remote";panel.sharingType = .none
    let paper=NSView(frame:NSRect(x:35,y:106,width:300,height:300))
    paper.wantsLayer=true;paper.layer?.backgroundColor=NSColor.white.cgColor
    let image=NSImageView(frame:NSRect(x:18,y:18,width:264,height:264))
    image.image=NSImage(cgImage:cg,size:code.extent.size)
    image.imageScaling = .scaleProportionallyUpOrDown
    paper.addSubview(image);panel.contentView?.addSubview(paper)
    let text=NSTextField(labelWithString:"Scan with Camera on the same Wi-Fi.")
    text.frame=NSRect(x:10,y:68,width:350,height:23);text.alignment = .center
    panel.contentView?.addSubview(text)
    for (i,pair) in [("Copy link",#selector(copyLink)),("Stop sharing",#selector(stopSharing))].enumerated(){
      let button=NSButton(title:pair.0,target:self,action:pair.1)
      button.frame=NSRect(x:30+i*160,y:20,width:150,height:34)
      panel.contentView?.addSubview(button)
    }
    panel.center();qrWindow=panel;NSApp.activate(ignoringOtherApps:true);panel.makeKeyAndOrderFront(nil)
  }
  @objc func copyLink(){
    guard let link=remote?.url else{return}
    NSPasteboard.general.clearContents();NSPasteboard.general.setString(link,forType:.string)
  }
  func respond(_ button:Button)->Data {
    let sender=NSMenuItem()
    switch button {
    case .previous:execute("previous track")
    case .toggle:execute("playpause")
    case .next:execute("next track")
    case .quieter,.louder:sender.representedObject=button == .quieter ? "-5":"5";level(sender)
    case .on,.off,.mute,.unmute,.up,.down:
      if hardware != nil {sender.representedObject=button.rawValue;control(sender)}
    case .connect:if !selected.isEmpty {route()}
    case .sleep,.cancel:sender.representedObject=button == .sleep ? "30":"0";schedule(sender)
    case .status:break
    }
    let playingNow=playing()
    let volume=playingNow == nil ? nil:execute("return sound volume")?.int32Value
    let title=playingNow == true ? execute("return name of current track & \" · \" & artist of current track")?.stringValue:nil
    let payload:[String:Any]=[
      "playing":playingNow == true,"player":player.rawValue,
      "track":title ?? (playingNow == nil ? "Check player on Mac":"Paused"),
      "volume":volume.map{"Player · \($0)%"} ?? "Player",
      "output":routeName,"selected":!selected.isEmpty,"busy":busy,
      "driver":hardware?.driver.rawValue ?? "",
      "details":target == nil ? info:selected,
      "timer":sleepTimer.deadline != nil,"feedback":message
    ]
    return (try? JSONSerialization.data(withJSONObject:payload)) ?? Data()
  }
}
