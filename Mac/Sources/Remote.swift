import Foundation
import Network
import Darwin

func lanAddresses()->[String] {
  var first:UnsafeMutablePointer<ifaddrs>?
  guard getifaddrs(&first)==0 else{return []}
  defer {freeifaddrs(first)}
  var result=[String]()
  var cursor=first
  while let p=cursor {
    let item=p.pointee
    cursor=item.ifa_next
    guard let a=item.ifa_addr, a.pointee.sa_family==AF_INET,
      String(cString:item.ifa_name).hasPrefix("en") else{continue}
    var buffer=[CChar](repeating:0,count:Int(NI_MAXHOST))
    if getnameinfo(a,socklen_t(a.pointee.sa_len),&buffer,socklen_t(buffer.count),nil,0,NI_NUMERICHOST)==0 {
      let ip=String(cString:buffer)
      if privateAddress(ip) && !result.contains(ip){result.append(ip)}
    }
  }
  return result
}
enum Button:String,CaseIterable {
  case status,previous,toggle,next,quieter,louder,on,off,mute,unmute,up,down,connect,sleep,cancel
}
enum Request:Equatable {
  case page,action(Button),reject
  static func parse(_ raw:String,host:String,token:String)->Request {
    let lines=raw.components(separatedBy:"\r\n")
    guard let request=lines.first else{return .reject}
    var headers=[String:String]()
    for line in lines.dropFirst() where !line.isEmpty {
      let parts=line.split(separator:":",maxSplits:1,omittingEmptySubsequences:false)
      guard parts.count==2 else{return .reject}
      let key=parts[0].lowercased()
      guard headers[key]==nil else{return .reject}
      headers[key]=parts[1].trimmingCharacters(in:.whitespaces)
    }
    guard headers["host"]==host,headers["origin"]==nil || headers["origin"]=="http://"+host else{return .reject}
    if request=="GET / HTTP/1.1"{return .page}
    let parts=request.split(separator:" ")
    guard parts.count==3,parts[0]=="POST",parts[2]=="HTTP/1.1",parts[1].hasPrefix("/api/"),
          !token.isEmpty,headers["authorization"]=="Bearer "+token,
          let button=Button(rawValue:String(parts[1].dropFirst(5))) else{return .reject}
    return .action(button)
  }
}

// This listener is opt-in and lives only for the current sharing session.
final class Remote {
  private let listener:NWListener
  private let ip:String
  private let token=UUID().uuidString+UUID().uuidString
  private var connections=[ObjectIdentifier:NWConnection]()
  private var running=true
  var handle:((Button)->Data)?
  var ready:((String?)->Void)?
  private(set) var url:String?
  init(ip:String) throws {
    guard privateAddress(ip) || ip=="127.0.0.1" else{throw Problem.invalid}
    self.ip=ip
    let params=NWParameters.tcp
    params.requiredLocalEndpoint = .hostPort(host:NWEndpoint.Host(ip),port:.any)
    listener=try NWListener(using:params)
  }
  func start(){
    listener.stateUpdateHandler={ [weak self] state in
      guard let self,self.running else{return}
      switch state{
      case .ready:
        guard let port=self.listener.port else{return}
        self.url="http://"+self.ip+":"+String(port.rawValue)+"/#"+self.token
        self.ready?(self.url)
      case .failed, .waiting: self.stop();self.ready?(nil)
      default:break
      }
    }
    listener.newConnectionHandler={ [weak self] c in
      guard let self,self.running,self.connections.count<12,
         case .hostPort(let host,_)=c.endpoint,case .ipv4(let address)=host,
         privateAddress(address.debugDescription) || self.ip=="127.0.0.1" else {c.cancel();return}
      self.connections[ObjectIdentifier(c)]=c
      c.start(queue:.main)
      self.receive(c,Data())
      DispatchQueue.main.asyncAfter(deadline:.now()+6){ [weak self,weak c] in
        if let c {self?.close(c)}
      }
    }
    listener.start(queue:.main)
  }
  func close(_ c:NWConnection){
    connections.removeValue(forKey:ObjectIdentifier(c));c.cancel()
  }
  func stop(){
    running=false;url=nil;listener.cancel()
    for c in connections.values {c.cancel()}
    connections.removeAll()
  }
  private func receive(_ c:NWConnection,_ partial:Data){
    c.receive(minimumIncompleteLength:1,maximumLength:8192){[weak self] part,_,done,error in
      guard let self,self.running,let part,error==nil,let port=self.listener.port else{c.cancel();return}
      let data=partial+part
      guard data.count<=8192 else{self.close(c);return}
      guard let end=data.range(of:Data("\r\n\r\n".utf8)) else{
        if done {self.close(c)}else{self.receive(c,data)}
        return
      }
      let request=Request.parse(String(decoding:data[..<end.lowerBound],as:UTF8.self),host:self.ip+":"+String(port.rawValue),token:self.token)
      var code="200 OK",mime="application/json",content=Data()
      switch request{
      case .page:
        mime="text/html; charset=utf-8"
        if let file=Bundle.main.url(forResource:"remote",withExtension:"html"),let page=try? Data(contentsOf:file){content=page}
        else{code="404 Not Found"}
      case .action(let button):content=self.handle?(button) ?? Data()
      case .reject:code="403 Forbidden"
      }
      let headers=["HTTP/1.1 "+code,"Connection: close","Cache-Control: no-store","Referrer-Policy: no-referrer","X-Content-Type-Options: nosniff","Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'","Content-Type: "+mime,"Content-Length: "+String(content.count),"",""]
      let payload=Data(headers.joined(separator:"\r\n").utf8)+content
      c.send(content:payload,completion:.contentProcessed{[weak self] _ in self?.close(c)})
    }
  }
}
