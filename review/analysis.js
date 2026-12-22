function check(ok,message='Check the field names, types and values against the example.'){
 if(!ok)throw new Error(message)
}
const valid=(...values)=>values.every(v=>typeof v==='string'&&v.trim())
const num=Number.isFinite
const key=s=>s.trim().toLowerCase()
const pct=(a,b)=>b?(100*a/b).toFixed(1)+'%':'—'

function analyze(rows){
 check(Array.isArray(rows)&&rows.length>0&&rows.length<=500&&rows.every(r=>r&&typeof r==='object'&&!Array.isArray(r)),'Supply 1–500 JSON records.')
 const seen=new Set()
return rows.map(({batch,source,warehouse})=>{
 check(valid(batch)&&!seen.has(key(batch))&&[source,warehouse].every(a=>Array.isArray(a)&&a.length===2&&a.every(Number.isSafeInteger)&&a[0]>=0))
 seen.add(key(batch))
 const count=warehouse[0]-source[0], cents=warehouse[1]-source[1]
 check(Number.isSafeInteger(cents))
 return [batch,count,cents,count||cents?'Investigate':'Matched']
})
}
if(typeof module!=='undefined')module.exports=analyze
