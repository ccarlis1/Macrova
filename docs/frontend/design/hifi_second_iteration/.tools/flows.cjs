
const {chromium}=require('playwright-core')
;(async()=>{
let b=await chromium.launch({channel:'chrome'}),p=await b.newPage({viewport:{width:360,height:800}}),url='file://'+process.cwd()+'/index.html'
p.setDefaultTimeout(2300)
p.on('pageerror',e=>console.log('ERROR',e.message,e.stack.slice(0,240)))
await p.goto(url)
let opts=await p.locator('aside option').allTextContents()
const click=t=>p.getByRole('button',{name:t,exact:typeof t==='string'}).first().click(),label=t=>p.getByLabel(t,{exact:true}).first(),fill=(t,v)=>label(t).fill(v),txt=t=>p.getByText(t,{exact:false}).first().waitFor({state:'visible'}),input=(ph,v)=>p.getByPlaceholder(ph).fill(v)
const shot=n=>p.screenshot({path:'.tools/'+n+'.png'})
async function test(n,name,fn){
 try{
 let id=opts.indexOf(name);if(id<0)throw Error(name)
 await p.goto(url+'?test='+n+'#'+id);await fn();console.log('PASS',n)
 }catch(e){console.log('FAIL',n,e.message.slice(0,220),(await p.locator('body').innerText()).slice(-350));await shot('fail'+n)}
}
const welcome='First run · Welcome',lib='Recipes · Library',today='Plan · Today'
await test(1,welcome,async()=>{await click('Get Started');await fill('Body weight (lb)','180');await click('Continue');await click('Continue');await fill('Daily calorie target (kcal)','2160');await click('Continue');await click('Continue');await click(/About you/);await fill('Name','Alex');await click('Return to review');await click('Complete');await click('Yes');await txt('Today, 16 Dec')})
await test(2,welcome,async()=>{await click('Get Started');for(let i=0;i<4;i++)await click('Skip');await click('Complete');await click('Build my own recipe');await click('Plan setup');await click('Set your calorie target');await txt('Daily calorie target')})
await test(3,lib,async()=>{await click(/New recipe/);await click('Build a recipe');await fill('Name','Quinoa greens');await click(/Add ingredient/);await input('Search ingredients','quinoa');await click('Search USDA');await click(/Quinoa, cooked/);await click(/Add ingredient/);await click(/Spinach/);await label('Unit').count();await p.getByLabel('Unit',{exact:true}).last().selectOption('cup');await click('Accept estimate');await fill('Servings','2');await click('Dinner');await input('Add a tag','quick');await p.getByPlaceholder('Add a tag').press('Enter');await input('Step 1','Serve.');await click('Save');await txt('Quinoa greens')})
await test(4,'Builder · New',async()=>{await click(/Add ingredient/);await input('Search ingredients','my pesto');await click('Search USDA');await txt('No USDA results');await click('Create custom ingredient');for(let t of ['Protein','Carbs','Fat'])await fill(t+' (g)','10');await click('Save ingredient');await txt('1 items')})
await test(5,today,async()=>{await click('Re-plan');await click(/Breakfast/);await fill('Time','08:15');await click('Done');await click(/Recipe pool/);await click('Filters');await click('Mexican');await click('Apply filters');await click(/Turkey chili/);await click(/Done/);await click('Generate plan');await txt('08:15')})
await test(6,'Setup · Empty grid',async()=>{await click('Sun 20 Dec · Breakfast');await click('Pin a recipe');await click('Pancakes');await click('No, keep pin');await click('Wed 16 Dec · Lunch');await click('Pin a recipe');await click('Turkey chili');await click('Yes');await click(/Breakfast.*Pancakes/);await click('Replace pin');await click('Done');await click('Generate plan');await txt('Cook 4 servings')})
await test(7,today,async()=>{await click(/Lunch/);await click('Mark cooked');await txt('✓ Cooked')})
await test(8,'Problem · Targets',async()=>{await click('Lower your daily protein target');await fill('Protein (g)','126');await click('Save');await click('Re-plan');await click('Generate plan');await txt('Cook 4 servings')})
await test(9,lib,async()=>{await input('Search recipes','Turkey');await click('Filters');await click('Favorites');await click('Apply filters');await click(/Turkey chili/);await click('Edit recipe');await fill('Name','Chili revised');await click('Save');await txt('Chili revised');await click('Delete');await p.locator('dialog button.primary').click();await click('Undo')})
await test(10,'Setup · Commitments',async()=>{await shot('grid');await click('Cancel');await click('Cancel batch');await click(/New batch/);await label('Recipe').selectOption('Dense bean salad');await click(/Lunch.*Free/);await click('Done');await txt('Dense bean salad')})
await test(11,'Tags',async()=>{await click(/New class/);await fill('Class name','Season');await click(/Add tag/);await fill('Tag','summer');await click('Save class');await click('Library');await click(/New recipe/);await click('Build a recipe');await input('Add a tag','sum');await txt('summer');await click('Close');if(await p.locator('dialog').isVisible())await p.locator('dialog button.primary').click();await click('Plan');await click('Re-plan');await click(/Recipe pool/);await click('Filters');await txt('summer')})
await b.close()
})()

