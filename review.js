'use strict';
const ar=document.documentElement.lang==='ar', by=id=>document.getElementById(id);
const stages=[
  {
    "words": "no failures",
    "sha": "ff19a4b6159fd2da3693cefb1765d786bcd65776bf4ea5a62fca543d1c6928a0",
    "status": "VERIFIED",
    "note": [
      "The wording matches the signed claim. The file matches too, and the test summary meets the policy.",
      "تطابق النص والملف مع البيان الموقّع، واستوفى ملخّص الاختبارات شروط القبول."
    ],
    "text": "Synthetic demo | VERIFIED VERIFIED (claim demo-test)\nJUnit summary: total=1, passed=1, failed=0, errors=0, skipped=0",
    "file": "release.attested.md"
  },
  {
    "words": "complete coverage",
    "sha": "1b35af33bf169087e2b2ace0128630eb32cede389670cee0dd8bbb3e98f60fe4",
    "status": "TAMPERED",
    "note": [
      "The wording changed. The signature still checks out, but the claim digest differs. The CLI stops here.",
      "تغيّرت الصياغة. ما زال التوقيع صحيحًا، لكن بصمة النص اختلفت، فتوقّف الفحص هنا."
    ],
    "text": "Synthetic demo | TAMPERED CLAIM_DIGEST_MISMATCH (claim demo-test)\nJUnit summary: total=1, passed=1, failed=0, errors=0, skipped=0",
    "file": "release.tampered.md"
  }
];
const samples=[...document.querySelectorAll('[data-sample]')];
function showStage(i){
  const data=stages[i], desk=by('try');
  samples.forEach((el,n)=>el.setAttribute('aria-pressed',String(i===n)));
  desk.classList.toggle('edited',!!i);
  by('claim').querySelector('mark').textContent=data.words;
  by('short').textContent=data.sha.slice(0,10)+'…';
  by('candidate').textContent=data.sha;
  by('fixture-status').querySelector('span').textContent=data.status;
  by('fixture-status').querySelector('small').textContent='exit '+i;
  by('fixture-status').querySelector('p').textContent=data.note[Number(ar)];
  if(ar)by('gloss').textContent=i?'«يشير تقرير الاختبار التجريبي إلى تغطية كاملة».':'«لم يرصد تقرير الاختبار التجريبي أي إخفاقات».';
  by('stage').textContent=data.file;
  by('transcript').textContent=data.text;
  desk.classList.remove('print');
  void desk.offsetWidth;
  desk.classList.add('print');
}
by("sample-controls").hidden=false;
samples.forEach((el,i)=>el.addEventListener('click',()=>showStage(i)));
const menu=by('menu'),links=by('links');
function toggleMenu(open){menu.setAttribute('aria-expanded',String(open));links.classList.toggle('open',open)}
menu.onclick=()=>{toggleMenu(!links.classList.contains('open'));if(links.classList.contains('open'))links.firstElementChild.focus()};
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&links.classList.contains('open')){toggleMenu(false);menu.focus()}});
document.addEventListener('click',e=>{if(!menu.contains(e.target))toggleMenu(false)});
document.addEventListener('focusin',e=>{if(!e.target.closest('.rail'))toggleMenu(false)});
let nav=[...links.children];
function activeLink(){
  let current=nav.filter(a=>by(a.dataset.nav).getBoundingClientRect().top<innerHeight*.36).pop()||nav[0];
  nav.forEach(a=>a===current?a.setAttribute('aria-current','location'):a.removeAttribute('aria-current'));
}
activeLink();addEventListener('scroll',activeLink,{passive:true});
let noticeTimer;
for(const btn of document.querySelectorAll('[data-copy]'))btn.onclick=async()=>{
  let pre=btn.previousElementSibling;
  try{await navigator.clipboard.writeText(pre.textContent);by('notice').textContent=ar?'نُسخ الأمر':'Copied to clipboard'}
  catch{let range=document.createRange();range.selectNodeContents(pre);getSelection().removeAllRanges();getSelection().addRange(range);by('notice').textContent=ar?'انسخ النص المحدّد':'Copy the selected text'}
  clearTimeout(noticeTimer);noticeTimer=setTimeout(()=>by('notice').textContent='',2300);
};
const boxes=[...by('review-checks').querySelectorAll('input')],key='attestwright-review-v5', field=s=>by('practice-'+s);
try{const saved=JSON.parse(localStorage.getItem(key));if(Array.isArray(saved))boxes.forEach((b,i)=>b.checked=saved[i]===true)}catch{}
function render(){
  const rows=[ar?'بطاقة مراجعة للتدريب':'Practice review',...boxes.map(b=>(b.checked?'[x] ':'[ ] ')+b.parentElement.textContent)];
  if(field('details').checked)rows.push(field('name').value,field('a').value);
  field('preview').textContent=rows.join('\n');
}
document.querySelector('.practice').addEventListener('input',()=>{render();field('status').textContent=''});
for(let id of ['save','delete'])field(id).onclick=()=>{
  try{
    if(id==='save'){localStorage.setItem(key,JSON.stringify(boxes.map(b=>b.checked)));field('status').textContent=ar?'حُفظت القائمة.':'Checklist saved.'}
    else{localStorage.removeItem(key);boxes.forEach(b=>b.checked=false);render();field('status').textContent=ar?'حُذفت القائمة المحفوظة.':'Saved checklist deleted.'}
  }catch{field('status').textContent=ar?'التخزين المحلي غير متاح.':'Local storage is unavailable.'}
};
field('export').onclick=()=>{
  const link=document.createElement('a');
  link.href=URL.createObjectURL(new Blob([field('preview').textContent],{type:'text/plain;charset=utf-8'}));
  link.download='practice-card.txt';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000);
};
field('controls').hidden=false;render();
