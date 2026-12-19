import Foundation

@main struct RemoteCheck {
  @MainActor static func main() async throws {
    let server=try Remote(ip:"127.0.0.1")
    var count=0
    server.handle={ button in
      count+=1
      return Data("{\"ok\":true}".utf8)
    }
    server.start()
    defer{server.stop()}
    for _ in 0..<50 where server.url == nil {try await Task.sleep(nanoseconds:100_000_000)}
    guard let address=server.url,let link=URL(string:address),let key=link.fragment else {throw Problem.offline}
    func check(_ path:String,_ token:String,_ method:String="POST",origin:String?=nil) async throws -> Int {
      var req=URLRequest(url:URL(string:path,relativeTo:link)!)
      req.httpMethod=method
      if !token.isEmpty{req.setValue("Bearer "+token,forHTTPHeaderField:"Authorization")}
      if let origin {req.setValue(origin,forHTTPHeaderField:"Origin")}
      let (data,response)=try await URLSession.shared.data(for:req)
      if path=="/" {precondition(String(decoding:data,as:UTF8.self).contains("SoundJetty"))}
      return (response as! HTTPURLResponse).statusCode
    }
    for (path,token,method,result) in [("/","","GET",200),("/api/on","","POST",403),("/api/on","wrong","POST",403),("/api/unlisted",key,"POST",403),("/api/toggle",key,"GET",403),("/api/status",key,"POST",200),("/api/toggle",key,"POST",200)]{
      let actual=try await check(path,token,method)
      precondition(actual==result)
    }
    let code=try await check("/api/off",key,origin:"http://example.invalid")
    precondition(code==403 && count==2)
    server.stop()
    precondition(server.url==nil)
    let replacement=try Remote(ip:"127.0.0.1")
    replacement.start()
    defer {replacement.stop()}
    for _ in 0..<50 where replacement.url == nil {try await Task.sleep(nanoseconds:100_000_000)}
    guard let second=replacement.url,let newURL=URL(string:second),let fresh=newURL.fragment else{throw Problem.offline}
    precondition(fresh != key)
    var req=URLRequest(url:URL(string:"/api/status",relativeTo:newURL)!)
    req.httpMethod="POST";req.setValue("Bearer "+key,forHTTPHeaderField:"Authorization")
    let (_,response)=try await URLSession.shared.data(for:req)
    precondition((response as! HTTPURLResponse).statusCode==403)
    print("Remote loopback passed including invalid token, cross-origin, commands and rotation")
  }
}
