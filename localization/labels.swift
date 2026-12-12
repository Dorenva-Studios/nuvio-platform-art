import AppKit
let data = try Data(contentsOf:URL(fileURLWithPath:"labels.json"))
let labels = try JSONDecoder().decode([String:String].self,from:data)
for (key,label) in labels {
 let w=1400,h=788
 let bmp=NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:w,pixelsHigh:h,bitsPerSample:8,samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:0,bitsPerPixel:0)!
 NSGraphicsContext.current=NSGraphicsContext(bitmapImageRep:bmp)
 var size:CGFloat=78
 var lines=[String]()
 var attrs:[NSAttributedString.Key:Any]=[:]
 while true {
  let font=NSFont(name:"AvenirNext-Heavy",size:size)!
  attrs=[.font:font,.foregroundColor:NSColor.white]
  lines=[]
  for word in label.components(separatedBy:" "){
   let next=(lines.last ?? "")+" "+word
   if lines.isEmpty || (next as NSString).size(withAttributes:attrs).width>580 {lines.append(word)}else{lines[lines.count-1]=next}
  }
  if lines.count<=2 && lines.allSatisfy({($0 as NSString).size(withAttributes:attrs).width<=580}){break}
  size-=1
 }
 for (i,line) in lines.enumerated() {
  let y=CGFloat(99)+CGFloat(lines.count-i-1)*size*1.11-(size*0.26)
  (line as NSString).draw(at:NSPoint(x:126,y:y),withAttributes:attrs)
  if i==0 {NSColor(srgbRed:0.98,green:0.69,blue:0.05,alpha:1).setFill(); NSBezierPath(ovalIn:NSRect(x:77,y:y+size*0.64-12,width:24,height:24)).fill()}
 }
 let path="layers/"+(key as NSString).lastPathComponent+".png"
 try bmp.representation(using:.png,properties:[:])!.write(to:URL(fileURLWithPath:path))
}
