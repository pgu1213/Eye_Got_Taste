const {chromium}=require('playwright');const fs=require('fs');
(async()=>{
 const b=await chromium.launch();const p=await b.newPage({viewport:{width:1920,height:1080},deviceScaleFactor:1});
 p.on('pageerror',e=>console.log('ERR',e.message));
 await p.goto('file:///tmp/vid/scene.html');await p.evaluate(()=>window.ready);
 fs.mkdirSync('/tmp/vid/frames',{recursive:true});
 for(let f=0;f<900;f++){await p.evaluate(t=>render(t),f/30);await p.screenshot({path:`/tmp/vid/frames/f${String(f).padStart(4,'0')}.jpg`,type:'jpeg',quality:95});if(f%100==0)console.log(f,new Date().toISOString())}
 await b.close();console.log('done');})();
