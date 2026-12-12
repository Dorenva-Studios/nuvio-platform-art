const sharp=require('sharp'),fs=require('fs'),path=require('path');
const labels=require('./labels.json');
process.chdir(path.dirname(__dirname));
// Bounds of the fixed English lettering on the reference 320px grid.
const bounds=[
157,159,113,150,111,112,96,
89,105,84,100,162,98,107,
72,92,133,127,91,105,92,
85,117,103,148,138,134,150,
87,80,141,144,108,130,165,
158,116,76,114,104,123,162,
94,111,78,117,125,114,95,
148,120,107,109,142,114,94,
106,90,134,84,151,134,104,
115,152,98,135,138,146,103,
113,143,94,110,101,87,69,
117,124,87,82,77,130,72,
79,91,98,90,111,84,84,
84,84,84,84,84,84,84,
84,147,110,117,154,110,157,
156,155];
const multiline=new Set([3,4,26,27,32,33,34,35,36,39,43,46,50,52,56,65,70,100,101,102,103,104,105,106]);
async function build(k,index){
 const {data,info:{width:w,height:h,channels:c}}=await sharp(k).removeAlpha().toColourspace('srgb').raw().toBuffer({resolveWithObject:true});
 if(c!==3 || Math.abs(w/h-16/9)>.01)throw Error(k);
 const scale=w/320, X=n=>Math.round(scale*n),end=X(bounds[index]+14),start=X(index===106?98:index===2||multiline.has(index)?115:135),bottom=X(index===2?147:169);
 const dest='localized/'+k+'.jpg';
 fs.mkdirSync(path.dirname(dest),{recursive:true});
 const raw={width:w,height:h,channels:c};
 const smooth=await sharp(data,{raw}).blur(X(6)).raw().toBuffer();
 const base=await sharp(data,{raw}).extract({left:0,top:start,width:X(13),height:bottom-start}).resize(1,1,{fit:'fill'}).raw().toBuffer();
 for(let y=start;y<bottom;y++)for(let x=X(12);x<end;x++){
  const i=(y*w+x)*3, a=Math.min(1,(end-x)/X(9),(y-start)/X(4),(bottom-y)/X(4),(x-X(12))/X(4));
  for(let j=0;j<3;j++){
   const top=smooth[((start-1)*w+x)*3+j],low=smooth[(bottom*w+x)*3+j],t=(y-start)/(bottom-start);
   const fill=base[j]*.45+(.55*((1-t)*top+t*low));
   data[i+j]=Math.round(data[i+j]*(1-a)+fill*a);
  }
 }
 const overlay=await sharp(path.join(__dirname,'layers',path.basename(k)+'.png')).resize(w,h,{fit:'fill'}).png().toBuffer();
 await sharp(data,{raw}).composite([{input:overlay}]).jpeg({quality:96,chromaSubsampling:'4:4:4'}).toFile(dest);
}
(async()=>{if(bounds.length!==Object.keys(labels).length)throw Error('missing bounds');
 for(let [i,k] of Object.keys(labels).entries())if(!process.argv[2]||k.startsWith(process.argv[2]+'/'))await build(k,i);
})().catch(e=>{console.error(e);process.exitCode=1})
