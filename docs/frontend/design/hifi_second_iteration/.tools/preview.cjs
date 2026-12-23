
const {chromium}=require('playwright-core')
;(async()=>{
const browser=await chromium.launch({channel:'chrome'})
const page=await browser.newPage({viewport:{width:1184,height:864}})
const url='file://'+process.cwd()+'/index.html'
await page.goto(url)
const choices=await page.locator('aside option').allTextContents()
for(const [target,set] of [['review',['Plan · Today','Setup · Commitments','Builder · Turkey chili']],['screens',['First run · Welcome','Recipes · Library','Plan · Meal detail']]]){
 await page.evaluate(({url,ids})=>{
 document.body.innerHTML=ids.map(i=>`<iframe src="${url}#${i}" style="display:block;width:368px;height:820px;border:none;border-radius:24px;box-shadow:0 8px 24px #30213220;margin-top:22px"></iframe>`).join('')
 document.body.style='display:flex;justify-content:center;gap:20px'
 },{url,ids:set.map(n=>choices.indexOf(n))})
 await page.waitForTimeout(1000)
 for(const f of page.frames().slice(1))await f.evaluate(()=>{document.querySelector('aside').style.display='none';document.querySelector('main').style.height='100dvh'})
 await page.waitForTimeout(350)
 await page.screenshot({path:target+'.png'})
}
await browser.close()
})()

