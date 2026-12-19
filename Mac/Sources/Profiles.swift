import AppKit

extension Hifjord {
  var profileKey:String {"profile."+(target?.id ?? "receiver:"+receiver.ip)}
  var profile:Profile {Profile.read(prefs.data(forKey:profileKey))}
  var hardware:Hardware? {
    if target == nil {return receiver.ip.isEmpty ? nil:Hardware(driver:.marantz,ip:receiver.ip)}
    return profile.hardware
  }
  var routeName:String {isolation.label ?? musicTarget ?? outputName()}

  func save(_ value:Profile) {
    prefs.set(try? JSONEncoder().encode(value),forKey:profileKey)
  }
  func profileMenu() {
    let m=submenu("Output profile","slider.horizontal.3")
    let p=profile
    option(m,"Player only",#selector(profileAction(_:)),"solo",p.isolated)
    option(m,"Reconnect if lost",#selector(profileAction(_:)),"retry",p.reconnect)
    option(m,"Connect at launch",#selector(profileAction(_:)),"launch",p.start)
    if target != nil {
      option(m,"Receiver · "+p.driver.rawValue+"…",#selector(pairHardware),"hardware",false)
      if p.hardware != nil {option(m,"Wake on connect",#selector(profileAction(_:)),"wake",p.wake)}
    }
    m.addItem(.separator())
    let level=NSMenuItem(title:"Player volume on connect",action:nil,keyEquivalent:"")
    m.addItem(level)
    for n in [-1,0,10,20,30,40,50,60,70,80,90,100] {
      option(m,n<0 ? "Keep current":"\(n)%",#selector(profileAction(_:)),String(n),(p.volume ?? -1)==n)
    }
  }
  @objc func profileAction(_ sender:NSMenuItem){
    guard !busy,let key=sender.representedObject as? String else{return}
    var p=profile
    switch key {
      case "solo":
        p.isolated.toggle(); resetRouting();disable()
        message="Reconnect to apply routing mode"
      case "retry":
        p.reconnect.toggle();recovery=Recovery()
        if routeName==selected {recovery.connected()}
      case "launch":p.start.toggle()
      case "wake":p.wake.toggle()
      default:
        guard let value=Int(key) else{return}
        p.volume=(0...100).contains(value) ? value:nil
    }
    save(p)
  }
  @objc func pairHardware(){
    guard !busy,target != nil else{return}
    configuring=true;defer{configuring=false}
    var p=profile
    let alert=NSAlert()
    alert.messageText="Hardware for "+selected
    alert.informativeText="Choose the receiver protocol and its local IPv4 address. Commands control the main zone. Only use this on a trusted home network."
    let types=NSPopUpButton(frame:NSRect(x:0,y:38,width:330,height:30))
    types.addItems(withTitles:Driver.allCases.map(\.rawValue))
    types.selectItem(withTitle:p.driver.rawValue)
    let field=NSTextField(frame:NSRect(x:0,y:0,width:330,height:26))
    field.placeholderString="Receiver IPv4 address";field.stringValue=p.address
    let group=NSView(frame:NSRect(x:0,y:0,width:330,height:70))
    group.addSubview(types);group.addSubview(field)
    alert.accessoryView=group
    alert.addButton(withTitle:"Save");alert.addButton(withTitle:"Cancel")
    NSApp.activate(ignoringOtherApps:true)
    guard alert.runModal()==(.alertFirstButtonReturn) else{return}
    let driver=Driver.allCases[types.indexOfSelectedItem]
    let ip=field.stringValue.trimmingCharacters(in:.whitespacesAndNewlines)
    guard driver == .none || privateAddress(ip) else {message="Use a private IPv4 address";return}
    p.driver=driver;p.address=driver == .none ? "":ip;p.wake=false
    save(p);message=""
    if driver != .none {probeHardware()}
  }
  @objc func probeHardware() {
    guard !busy,let hw=hardware else{return}
    busy=true
    Task{
      defer{busy=false}
      do {message=try await hw.power() ? "Receiver on":"Receiver in standby"}
      catch {message="Check receiver address and protocol"}
    }
  }
  func sendHardware(_ cmd:Command){
    guard !busy,let hw=hardware else{return}
    busy=true
    Task{
      defer{busy=false}
      do{
        if cmd == .on {try await hw.wake()}else{try await hw.send(cmd)}
        message="Sent to "+hw.driver.rawValue
      }catch{message="Receiver did not confirm request"}
    }
  }
  func resetRouting(){
    recovery=Recovery()
    isolation.stop()
    if musicTarget != nil {restoreMusic()}
    musicTarget=nil
  }
  func confirmRoute(){
    recovery.connected()
    armIfConnected()
    if let v=profile.volume,(0...100).contains(v),
      !NSRunningApplication.runningApplications(withBundleIdentifier:player.bundle).isEmpty {
      execute("set sound volume to \(v)")
    }
  }
  func failedRoute(){
    if profile.reconnect {
      recovery.failure(now:Date(),current:outputName())
      if recovery.pending == nil {message="Reconnect stopped · choose Connect to try again"}
    }
  }
  @objc func cancelRetries(){recovery=Recovery();message="Reconnection cancelled"}
  func maintainRoute(){
    guard !busy,!selected.isEmpty else{return}
    if let uid=isolation.uid,!outputs().contains(where:{$0.id==uid}) {isolation.stop()}
    if musicTarget != nil && !musicMatches(){musicTarget=nil}
    if recovery.active && routeName != selected {
      recovery.active=false
      session=Session()
      if profile.reconnect && !prefs.bool(forKey:"guardOutput") {
        let current=outputName()
        // Respect a switch to a different available output.
        if !choices.contains(where:{$0.label==selected}) || current==previousOutput || current.isEmpty {
          failedRoute()
        }
      }
    }
    if recovery.pending != nil && routeName==selected && (!profile.isolated || isolation.label != nil || musicTarget != nil) {
      confirmRoute()
    }
    if recovery.ready(now:Date(),current:outputName()) {retryRoute()}
  }
  func retryRoute(){
    if let target {switchOutput(target)}
    else {perform(routing:true){try await self.connect(automatic:false)}}
  }
}

extension Hifjord {
  // Only pass a numeric index into AppleScript. Names are untrusted Bonjour data.
  func musicDevices(_ query:String)->[String] {
    guard let list=execute("return name of "+query),list.numberOfItems>0 else{return []}
    return (1...list.numberOfItems).compactMap{list.atIndex($0)?.stringValue}
  }
  func musicMatches()->Bool {
    guard player == .music, let musicTarget else{return false}
    return musicDevices("current AirPlay devices").contains(musicTarget)
  }
  func restoreMusic(){
    defer{priorMusic=[]}
    guard musicMatches(),!priorMusic.isEmpty else{return}
    let available=musicDevices("every AirPlay device")
    let ids=priorMusic.compactMap{ n in available.firstIndex(of:n).map{"AirPlay device "+String($0+1)} }
    if !ids.isEmpty {execute("set current AirPlay devices to {"+ids.joined(separator:",")+"}")}
  }
  func playerRoute(_ label:String) async ->Bool{
    guard !NSRunningApplication.runningApplications(withBundleIdentifier:player.bundle).isEmpty else {
      message="Open "+player.rawValue+" and reconnect";return false
    }
    if player == .music && target?.device == nil {
      let devices=musicDevices("every AirPlay device")
      if let index=devices.firstIndex(of:label) {
        if musicTarget == nil {priorMusic=musicDevices("current AirPlay devices")}
        execute("set current AirPlay devices to {AirPlay device "+String(index+1)+"}")
        musicTarget=label
        for _ in 0..<6 {
          if musicMatches(){return true}
          try? await Task.sleep(nanoseconds:500_000_000)
        }
        musicTarget=nil
      }
    }
    let available=outputs()
    guard let out=available.first(where:{$0.id==target?.id}) ?? available.first(where:{$0.label==label}) else {
      message="Player only needs a Mac audio device or Music AirPlay"
      return false
    }
    do {try isolation.start(player:player,endpoint:out);return true}
    catch {message="Check System Audio Recording permission and device";return false}
  }
  @objc func pickPlayerOnly(_ sender:NSMenuItem){
    guard !busy,let key=sender.representedObject as? String,let e=choices.first(where:{$0.id==key}) else{return}
    clearTarget();target=e
    prefs.set(e.id,forKey:"destination");prefs.set(e.label,forKey:"label")
    var p=profile;p.isolated=true;save(p);route()
  }
}
