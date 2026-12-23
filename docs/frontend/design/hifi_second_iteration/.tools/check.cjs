
const {chromium}=require('playwright-core')
;(async()=>{
let b=await chromium.launch({channel:'chrome'}),p=await b.newPage({viewport:{width:+process.argv[2]||360,height:800}}),url='file://'+process.cwd()+'/index.html'
p.on('pageerror',e=>console.log('ERROR',e.message,e.stack.slice(0,220)))
p.on('request',r=>{if(!r.url().startsWith('file:'))console.log('unexpected request')})
await p.goto(url)
let opts=await p.locator('aside option').allTextContents()
console.log(opts.length)
for(let [i,t] of opts.entries()){
 await p.goto(url+'?pass='+i+'#'+i)
 await p.evaluate(()=>document.fonts.ready);await p.evaluate(()=>document.getAnimations().forEach(a=>a.finish()))
 let overflow=await p.evaluate(()=>[...document.querySelectorAll('main,section,header,footer,button,dialog,.grid')].filter(x=>x.clientWidth&&x.scrollWidth>x.clientWidth+2).map(x=>x.className+' '+x.textContent.slice(0,25)))
 if(overflow.length)console.log(t,overflow)
 if(!process.argv[2]&&[0,1,2,3,4,5,6,7,15,28,30,36,37,40,43,44,45,46,47,49,53,54,55,56,57,58,59].includes(i))await p.screenshot({path:'.tools/'+i+'.png'})
}
await b.close()
})()

