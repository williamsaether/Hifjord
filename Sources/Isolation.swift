import AppKit
import CoreAudio

// The tap is the only input in this private aggregate. Physical input streams
// are disabled. Reject any layout other than a single stereo pair.
func copyStereo(_ src:UnsafeMutableAudioBufferListPointer,_ dst:UnsafeMutableAudioBufferListPointer) {
  guard let last=src.last, src.count==(last.mNumberChannels==1 ? 2:1), !dst.isEmpty else {return}
  let planar=last.mNumberChannels==1
  guard last.mNumberChannels==2 || (planar && src.count>=2 && src[src.count-2].mNumberChannels==1)
  else{return}
  let left=planar ? src[src.count-2]:last
  guard let l=left.mData?.assumingMemoryBound(to:Float.self),
        let r=last.mData?.assumingMemoryBound(to:Float.self) else{return}
  let step=planar ? 1:2
  let frames=Int(min(left.mDataByteSize,last.mDataByteSize))/4/step
  var channel=0
  for output in dst {
    let stride=Int(output.mNumberChannels)
    guard channel<2,stride>0,let samples=output.mData?.assumingMemoryBound(to:Float.self) else{return}
    let count=min(frames,Int(output.mDataByteSize)/4/stride)
    for c in 0..<min(stride,2-channel) {
      let side=channel+c
      let input=side==0 ? l:r
      let offset=planar ? 0:side
      for i in 0..<count { samples[i*stride+c]=input[i*step+offset] }
    }
    channel+=stride
  }
}

final class IsolatedOutput {
  private var tap:AudioObjectID=0
  private var aggregate:AudioObjectID=0
  private var proc:AudioDeviceIOProcID?
  private(set) var uid:String?
  private(set) var label:String?
  func stop(){
    if let proc {AudioDeviceStop(aggregate,proc); AudioDeviceDestroyIOProcID(aggregate,proc)}
    if aggregate != 0 {AudioHardwareDestroyAggregateDevice(aggregate)}
    if tap != 0 {AudioHardwareDestroyProcessTap(tap)}
    tap=0;aggregate=0;proc=nil;label=nil;uid=nil
  }
  deinit {stop()}
  func start(player:Player,endpoint:Endpoint) throws {
    stop()
    guard endpoint.id.hasPrefix("mac:"), outputs().contains(where:{$0.id==endpoint.id}),
          let app=NSRunningApplication.runningApplications(withBundleIdentifier:player.bundle).first else { throw Problem.offline }
    var pid=app.processIdentifier
    var address=AudioObjectPropertyAddress(mSelector:kAudioHardwarePropertyTranslatePIDToProcessObject,mScope:kAudioObjectPropertyScopeGlobal,mElement:0)
    var id:AudioObjectID=0, size:UInt32=4
    let status=AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject),&address,4,&pid,&size,&id)
    let description:CATapDescription
    if #available(macOS 26.0,*) {
      description=CATapDescription(stereoMixdownOfProcesses:[])
      description.bundleIDs=[player.bundle]
      description.isProcessRestoreEnabled=true
    }else{
      guard status==noErr,id != 0 else{throw Problem.offline}
      description=CATapDescription(stereoMixdownOfProcesses:[id])
    }
    description.isPrivate=true
    description.name="SoundJetty "+player.rawValue
    description.muteBehavior = .mutedWhenTapped
    guard AudioHardwareCreateProcessTap(description,&tap)==noErr else {stop();throw Problem.failed}
    let target=String(endpoint.id.dropFirst(4))
    let config:[String:Any]=[
      kAudioAggregateDeviceNameKey:"SoundJetty private route",
      kAudioAggregateDeviceUIDKey:"SoundJetty."+UUID().uuidString,
      kAudioAggregateDeviceIsPrivateKey:true,
      kAudioAggregateDeviceMainSubDeviceKey:target,
      kAudioAggregateDeviceSubDeviceListKey:[[kAudioSubDeviceUIDKey:target,kAudioSubDeviceInputChannelsKey:0]],
      kAudioAggregateDeviceTapListKey:[[kAudioSubTapUIDKey:description.uuid.uuidString,kAudioSubTapDriftCompensationKey:true]],
      kAudioAggregateDeviceTapAutoStartKey:true
    ]
    guard AudioHardwareCreateAggregateDevice(config as CFDictionary,&aggregate)==noErr else {stop();throw Problem.failed}
    let code=AudioDeviceCreateIOProcIDWithBlock(&proc,aggregate,nil){_,input,_,output,_ in
      copyStereo(UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating:input)),UnsafeMutableAudioBufferListPointer(output))
    }
    guard code==noErr, let token=proc,AudioDeviceStart(aggregate,token)==noErr else {stop();throw Problem.failed}
    uid=endpoint.id;label=endpoint.label
  }
}
