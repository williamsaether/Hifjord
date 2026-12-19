import Foundation
import CoreAudio
func features() throws {
  let sample=Profile(driver:.yamaha,address:"10.0.0.5",volume:25,reconnect:true,start:true,isolated:true,wake:true)
  let stored=try JSONEncoder().encode(sample)
  let p=Profile.read(stored)
  precondition(p.hardware?.driver == .yamaha && p.volume==25 && p.reconnect && p.start && p.isolated && p.wake)
  precondition(Profile.read(Data()).hardware==nil)
  precondition(Profile(driver:.onkyo,address:"8.8.8.8").hardware==nil)
  var recovery=Recovery()
  let now=Date()
  for delay in [2,5,12,30] {
    recovery.failure(now:now,current:"Desk")
    precondition(!recovery.ready(now:now,current:"Desk"))
    precondition(recovery.ready(now:now.addingTimeInterval(Double(delay)),current:"Desk"))
  }
  recovery.failure(now:now,current:"Desk")
  precondition(recovery.pending==nil)
  recovery.connected()
  recovery.failure(now:now,current:"Desk")
  precondition(!recovery.ready(now:now.addingTimeInterval(10),current:"Other") && recovery.pending==nil)
  var data=ISCP.packet("MVL1A")+ISCP.packet("PWR01").prefix(16)
  let initial=try ISCP.extract(&data,prefix:"PWR")
  precondition(initial==nil)
  data.append(ISCP.packet("PWR01").dropFirst(16))
  let full=try ISCP.extract(&data,prefix:"PWR")
  precondition(full=="01" && data.isEmpty)
  var bad=Data(repeating:1,count:16)
  do {_=try ISCP.extract(&bad,prefix:"PWR");preconditionFailure()}catch Problem.invalid{}
  let commands:[Command]=[.on,.off,.mute,.unmute,.up,.down]
  precondition(commands.map(\.onkyo)==["PWR01","PWR00","AMT01","AMT00","MVLUP","MVLDOWN"])
  precondition(commands.map(\.yamaha)==["setPower?power=on","setPower?power=standby","setMute?enable=true","setMute?enable=false","setVolume?volume=up&step=1","setVolume?volume=down&step=1"])
  precondition(commands.map(\.rawValue)==["PWON","PWSTANDBY","MUON","MUOFF","MVUP","MVDOWN"])
  let src=AudioBufferList.allocate(maximumBuffers:1)
  let dst=AudioBufferList.allocate(maximumBuffers:2)
  defer{free(src.unsafeMutablePointer);free(dst.unsafeMutablePointer)}
  var values:[Float]=[0.1,-0.2,0.3,-0.4]
  var left=[Float](repeating:0,count:2),right=left
  values.withUnsafeMutableBytes {input in
    left.withUnsafeMutableBytes {l in
      right.withUnsafeMutableBytes {r in
        src[0]=AudioBuffer(mNumberChannels:2,mDataByteSize:16,mData:input.baseAddress)
        dst[0]=AudioBuffer(mNumberChannels:1,mDataByteSize:8,mData:l.baseAddress)
        dst[1]=AudioBuffer(mNumberChannels:1,mDataByteSize:8,mData:r.baseAddress)
        copyStereo(src,dst)
        input.initializeMemory(as:UInt8.self,repeating:0)
        copyStereo(dst,src)
      }
    }
  }
  precondition(left==[0.1,0.3] && right==[-0.2,-0.4] && values==[0.1,-0.2,0.3,-0.4])
  print("Profiles, recovery, receiver packets and stereo buffers passed")
}
