import AppKit

struct Profile:Codable {
  var driver:Driver = .none
  var address=""
  var volume:Int?
  var reconnect=false
  var start=false
  var isolated=false
  var wake=false
  var hardware:Hardware? {
    driver != .none && privateAddress(address) ? Hardware(driver:driver,ip:address):nil
  }
  static func read(_ data:Data?) -> Profile {
    guard let data,let value=try? JSONDecoder().decode(Profile.self,from:data) else{return Profile()}
    return value
  }
}

struct Recovery {
  var pending:Date?
  var attempt=0
  var active=false
  var fallback:String?
  mutating func connected(){self=Recovery(); active=true}
  mutating func failure(now:Date,current:String){
    active=false
    if fallback==nil {fallback=current}
    let delays:[TimeInterval]=[2,5,12,30]
    pending=attempt<delays.count ? now.addingTimeInterval(delays[attempt]):nil
    attempt+=1
  }
  mutating func ready(now:Date,current:String)->Bool{
    guard let pending else{return false}
    if current != fallback && !current.isEmpty && fallback != "" {self=Recovery();return false}
    guard now>=pending else{return false}
    self.pending=nil
    return true
  }
}

