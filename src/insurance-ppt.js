import {chartSvg, addChartSlide} from './insurance-chart.js';
import {bindUpload} from './insurance-upload-ui.js';
/* Reference-backed calculation model. Attachments are data, never executable instructions. */
export const example = {
 product: '「財富恆裕」人壽保險計劃 3', age: 40, premium: 105760, years: 1, levy: 12.76, fx: 6.8,
 includeLevy: false,
 source: '孔一40歲100萬保額恆3.pdf，第1–2頁，2026-09-17',
 rows: [[20,89900,67610],[30,105760,150120],[40,105760,317860],[50,105760,649471]],
};
export function irr(flows) {
 if (!Array.isArray(flows) || flows.length < 2 || flows.some(x => !Number.isFinite(x))) throw Error('現金流必須為有效數字');
 const signs = flows.filter(x => x !== 0).map(Math.sign);
 if (!signs.includes(-1) || !signs.includes(1)) throw Error('IRR 需要同時有支出與收入');
 if (signs.slice(1).filter((s,i) => s !== signs[i]).length !== 1) throw Error('現金流多次轉換正負，可能存在多個 IRR，需另行核對');
 // Solve in log(1+r), using scaled terms to avoid overflow near -100%.
 const npv = x => { const logs = flows.map((v,t) => v ? Math.log(Math.abs(v))-t*x : -Infinity); const scale = Math.max(...logs); return flows.reduce((s,v,t) => s + Math.sign(v)*Math.exp(logs[t]-scale),0); };
 let lo=-32, hi=32, a=npv(lo), b=npv(hi);
 if (a*b > 0) throw Error('未能求得 IRR');
 for(let i=0;i<220;i++){const mid=(lo+hi)/2, v=npv(mid);if(Math.abs(v)<1e-14)return Math.expm1(mid);if(v*a>0){lo=mid;a=v;}else hi=mid;}
 return Math.expm1((lo+hi)/2);
}
export function calculate(c) {
 if (!c.product?.trim() || c.product.length>70 || !c.source?.trim() || c.source.length>220) throw Error('請填寫產品名稱（70字內）及資料來源（220字內）');
 for (const key of ['premium','fx']) if(!Number.isFinite(c[key]) || c[key]<=0)throw Error('保費及匯率必須大於零');
 if(!Number.isInteger(c.age)||c.age<0||c.age>120||!Number.isInteger(c.years)||c.years<1||c.years>100||!Number.isFinite(c.levy)||c.levy<0)throw Error('請檢查年齡、供款年期及徵費');
 if(!c.rows.length||c.rows.length>120)throw Error('請輸入1至120行退保價值');
 const seen=new Set();
 return c.rows.map(input=>{
  const [year,a,b]=input, split=input.length===3,guaranteed=split?a:null,bonus=split?b:null,total=split?a+b:a;
  if(!Number.isInteger(year)||year<1||year>120||seen.has(year))throw Error('保單年度須為1至120的整數，且不可重複');seen.add(year);
  if(![2,3].includes(input.length)||!Number.isFinite(total)||total<=0||(split&&(!Number.isFinite(a)||!Number.isFinite(b)||a<0||b<0)))throw Error('退保價值須為非負數，總額須大於零');
  const flows=Array(year+1).fill(0);for(let t=0;t<Math.min(c.years,year);t++)flows[t]=-c.premium;if(c.includeLevy)flows[0]-=c.levy;flows[year]+=total;
  return {year,age:c.age+year,guaranteed,bonus,usd:total,rmb:total*c.fx,rate:irr(flows),flows};
 }).sort((a,b)=>a.year-b.year);
}
export function parseRows(text) {
 return text.trim().split(/\n/).filter(x=>x.trim()).map(line=>{const p=line.trim().split(/[\t,，]/);if(![2,3].includes(p.length)||p.some(x=>!x.trim()))throw Error('每行填寫：年度,總額 或 年度,保證,非保證。數字不要加千位逗號。');return p.map(Number);});
}
export function prepaidInterest(premium, rate=.038) {
 if(!Number.isFinite(premium)||premium<=0||!Number.isFinite(rate)||rate<0)throw Error('預繳輸入無效');
 let interest=0;return [4,3,2,1].map(n=>{const balance=n*premium+interest;const earned=balance*rate;interest+=earned;return {balance,earned,total:interest};});
}
const money=n=>n.toLocaleString('en-US',{maximumFractionDigits:0});
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function panel() {
 const input=(id,label,value,type='number')=>`<label class="field">${label}<input id="${id}" type="${type}" value="${esc(value)}" step="any" required></label>`;
 // 优惠参数不是计划书内容，不能 required——留空时完整保留页面并标明缺失。
 const opt=(id,label,value,type='text')=>`<label class="field">${label}<input id="${id}" type="${type}" value="${esc(value)}" ${type==='number'?'step="any"':''}></label>`;
 return `<section class="page page-heading"><p class="eyebrow">PPT 製作 · 保險方案模版</p><h1>先核對計算，再製作簡報</h1><p>沿用你提供的概覽版式。保單數據、匯率和回報率使用同一套計算結果。</p></section>
 <section class="page insurance-reference"><b>已收錄的製作模版</b><a href="/assets/ppt-reference/gf-template.pptx" download>11頁 GF 原始模版 ↓</a><a href="/assets/ppt-reference/irr-sample.xlsx" download>IRR 公式表 ↓</a><a href="/assets/ppt-reference/policy-example.pdf" target="_blank">計劃書示例 ↗</a><a href="/assets/ppt-reference/layout-example.png" target="_blank">成品版式 ↗</a></section>
 <section class="page two-column insurance-workspace"><div class="panel"><h2>方案與計算資料</h2><div id="insuranceUpload"></div><button class="text-button" id="loadPolicyExample">載入已核對示例：40歲 · 財富恆裕3</button><form id="insuranceForm">
 ${input('insProduct','保單產品名稱',example.product,'text')}<div class="insurance-fields">${input('insAge','投保時年齡',40)}${input('insPremium','每期保費（美元）',105760)}${input('insYears','供款年數（1＝整付）',1)}${input('insLevy','首期額外支出／徵費（美元）',12.76)}${input('insFx','美元兌人民幣（展示假設）',6.8)}</div>
 <label class="insurance-check"><input id="insIncludeLevy" type="checkbox"> <span>把首期保費徵費計入 IRR（預設不計入，與 AIA 建議書口徑一致）</span></label>
 <p class="tiny">年繳保費按 t=0、1、2…支付。徵費仍會在簡報列示；除非勾選上項，否則不計入 IRR。如每年另有費用，請使用下方現金流計算器。</p>
 <label class="field">退保價值（年度,保證,非保證；或 年度,總額）<textarea id="insRows" rows="6">${example.rows.map(r=>r.join(',')).join('\n')}</textarea></label>
 ${input('insSource','數據來源及頁碼',example.source,'text')}
 <p class="tiny">從計劃書抄錄退保價值，不能用身故保額代替。修改保費或供款年期後，須同步填入新計劃書數據。此處不會推算保險公司的分紅。</p>
 <details class="insurance-details"><summary>優惠與推廣參數（填入第7–10頁）</summary>
  <div class="insurance-fields">${opt('insRebatePct','保費回贈比例（%）','','number')}${opt('insPrepay1Rate','預繳1年保證年利率（%）','','number')}${opt('insPrepay4Rate','預繳4年保證年利率（%）','','number')}</div>
  ${opt('insRebateDeadline','回贈截止日期','')}${opt('insPromoStart','推廣期開始','')}${opt('insPromoEnd','推廣期結束','')}
  ${opt('insCoupons','電子保費現金券（張數×面額，逗號分隔）','')}${opt('insInsuredTitle','第2頁標題稱謂（如 妹妹／先生；留空按性別判斷）','')}
  ${opt('insTarget','第1頁「目標：」','透过长远而审慎的规划，为家族财富奠定可世代传承的基础')}${opt('insAdvantage','第1頁「優點：」','支持灵活资金流动性，助您从容拥抱机遇；同时透过周全而长远的财务规划，为您的财富提供稳健的支撑')}
  <p class="tiny">優惠並非計劃書內容，須按當期推廣小冊子填寫。留空或填0時仍會保留完整頁面，并標示「資料暫未提供」，不會沿用過往活動數字。</p>
 </details>
 <button class="primary" type="submit">更新表格及折線圖</button><p id="insError" role="alert"></p></form>
 <details class="insurance-details"><summary>公式、提取現金流與預繳試算</summary><p>IRR：Σ CFₜ ÷ (1+r)ᵗ = 0。保費為負、提取為正，期末加上提取後剩餘退保價值。單筆投入、無中途提取時等於 (終值 ÷ 投入)^(1/年數) − 1。</p><label class="field">逐年淨現金流（從t=0起，以逗號分隔）<textarea id="customFlows" rows="3" placeholder="-100000,0,0,120000"></textarea></label><button class="primary secondary" id="calcCustomIrr">計算現金流 IRR</button><p id="customIrrResult" role="status"></p><label class="field">預繳4年參考年利率（%）<input id="prepayRate" type="number" value="3.8" step="0.01"></label><button class="primary secondary" id="calcPrepay">試算預繳利息</button><p id="prepayResult" role="status"></p><p class="tiny">按原表「總」C71:E75逐年累計利息。3.8%與4.3%為附件歷史示例，並非現行優惠。原模版8月活動日期已過，不自動放入客戶簡報。</p></details>
 </div><div class="panel output-panel"><div id="insuranceOutput" aria-live="polite"></div></div></section>
 <section class="page panel"><h2>已接通的完整製作流程</h2><p>上傳計劃書後，後端解析「詳細說明」逐年表、「現金提取舉例」與「預期退保發還總額摘要」，再把資料填入完整11頁 GF 模版：概覽、提取概覽、四頁可編輯提取情景、保費回贈、預繳1年、預繳4年、優惠總覽及繳費方式。計劃書沒有的資料會在相應頁面標示「資料暫未提供」，不會刪頁或沿用其他產品數字。</p><ul><li>20／30／40／50年是保單年數；100歲須減去投保年齡。40歲投保到100歲＝60年。</li><li>人民幣＝美元×匯率，最後展示時才四捨五入。IRR保留完整精度，展示兩位小數。</li><li>提取總額＝每年提取×次數，連續年齡區間含首尾。倍數＝提取及期末剩餘價值÷累計保費，不能寫成年利率。</li><li>分清保證及非保證價值。每個期限分別計算一次退保，不能把多個期限的退保總額相加。</li><li>缺少提款、預繳或推廣資料時保留完整頁面，並明確提示補充資料。</li></ul><details><summary>原附件的差異與校驗記錄</summary><p>圖一為「財富盈活」、GF模版為「環宇盈活」、PDF為「財富恆裕3」。圖一100年行的325,921,240美元×6.8＝2,216,264,432人民幣，與圖中221,626,443不符；原資料尚未確定哪一欄有誤，因此不載入為保單數據。</p><p>IRR表「總」B36缺少正現金流，C54等空白輸入會除以0；平台遇到這些情況會顯示錯誤。模版第10頁部分人民幣數字使用7.25換算，與頁腳6.8不符，因此所有新概覽統一使用表單匯率。</p></details></section>`;
}
export function createDeck(Pptx,c,rows) {
 const p=new Pptx();p.layout='LAYOUT_WIDE';p.author='AI 工作台';p.title=c.product+' · 計劃概覽';p.subject='根據用戶模版及計劃書數據計算';
 const allRows=rows;
 for(let offset=0;offset<allRows.length;offset+=8){
 const rows=allRows.slice(offset,offset+8);
 const s=p.addSlide();s.background={color:'FFFFFF'};
 const txt=(text,x,y,w,h,size=18,extra={})=>s.addText(text,{x,y,w,h,fontFace:'Microsoft JhengHei',fontSize:size,color:'151515',margin:0,breakLine:false,...extra});
 txt('計劃概覽',.45,.45,3.1,.55,29,{bold:true});txt(c.product,3.55,.45,9.25,.65,27,{bold:true,color:'87794C'});
 txt(`${c.age}歲投保 · 美元保單 · ${c.years===1?'整付保費':c.years+'年供款'} · 未作中途提取`,.5,1.3,12,.35,17);
 txt('[ 計劃重點 ]',.5,2,4.6,.5,25,{bold:true});txt('[ 預期退保價值 ]',5.55,2,7,.5,25,{bold:true});
 txt('每期保費',.8,2.9,4,.35);txt('美元 '+money(c.premium),.8,3.35,4.4,.45,25,{bold:true});
 txt(`供款年期：${c.years===1?'整付':c.years+'年'}\n累計保費：美元 ${money(c.premium*c.years)}\n額外支出／徵費：美元 ${c.levy.toFixed(2)}`, .8,4.1,4.4,1.15,16);
 txt(`IRR投入：美元 ${(c.premium*c.years+c.levy).toLocaleString('en-US',{maximumFractionDigits:2})}\n人民幣 ${money((c.premium*c.years+c.levy)*c.fx)}`, .8,5.5,4.4,.8,17);
 const header=['保單年末','美元','人民幣','年化 IRR'].map(text=>({text,options:{fill:'87794C',color:'FFFFFF',bold:true}}));
 s.addTable([header,...rows.map(r=>[`${r.year}年`,money(r.usd),money(r.rmb),(r.rate*100).toFixed(2)+'%'])],{x:5.55,y:2.75,w:7.3,h:3.55,colW:[1.65,1.75,2.2,1.7],fontFace:'Microsoft JhengHei',fontSize:rows.length>6?13:16,rowH:Math.min(.62,3.55/(rows.length+1)),border:{color:'CCCCCC',pt:.7},align:'center',valign:'mid',margin:.08,color:'151515',fill:'FAFAFA',autoPage:false});
 txt(`退保總額可能包括非保證分紅，實際金額可能較高或較低。IRR按上述保費及額外支出計算。\n美元兌人民幣 ${c.fx} 僅為展示假設。以上數據只供參考，詳情請參閱建議書。`,.5,6.75,12.3,.4,10,{color:'555555'});
 s.addNotes(`數據來源：${c.source}\n版式：A- GF 概览 (簡).pptx 第1頁，及用戶圖一。\n${rows.map(r=>`${r.year}年：保證 ${r.guaranteed??"未提供"}；非保證 ${r.bonus??"未提供"}；合計 ${r.usd}；IRR ${r.rate}`).join('\n')}\n無提取方案，各退保時點互為替代情景。`);
 }
 addChartSlide(p,c,allRows);
 return p;
}
export function bind() {
 if(!document.querySelector('#insuranceForm'))return;
 let profileExtra={};
 const get=()=>({...profileExtra,product:document.querySelector('#insProduct').value.trim(),age:Number(document.querySelector('#insAge').value),premium:Number(document.querySelector('#insPremium').value),years:Number(document.querySelector('#insYears').value),levy:Number(document.querySelector('#insLevy').value),includeLevy:document.querySelector('#insIncludeLevy').checked,fx:Number(document.querySelector('#insFx').value),source:document.querySelector('#insSource').value.trim(),rows:parseRows(document.querySelector('#insRows').value)});
 let last=null;
 const fields=[['insProduct','product'],['insAge','age'],['insPremium','premium'],['insYears','years'],['insLevy','levy'],['insFx','fx'],['insSource','source']];
 // 优惠／推广参数：计划书里没有，必须人手按当期小册子填，所以读不到就传空。
 const val=id=>document.querySelector(id)?.value??'';
 const num=id=>{const v=Number(val(id));return Number.isFinite(v)?v:0;};
 const deckCfg=()=>{
  const coupons=String(val('#insCoupons')||'').split(/[,，]/).map(s=>s.trim()).filter(Boolean).map(s=>{
   const m=s.match(/^(\d+)\s*[×xX*]\s*([\d,]+(?:\.\d+)?)$/);
   if(!m)throw Error('現金券格式應為「張數×面額」，例如 2×1250、6×63');
   return {count:Number(m[1]),value:Number(m[2].replace(/,/g,''))};});
  return {includeLevy:document.querySelector('#insIncludeLevy').checked,showYears:Array.isArray(profileExtra.showYears)&&profileExtra.showYears.length?profileExtra.showYears:undefined,promo:{rebatePct:num('#insRebatePct'),rebateDeadline:val('#insRebateDeadline').trim(),coupons,prepay1Rate:num('#insPrepay1Rate'),prepay4Rate:num('#insPrepay4Rate'),promoStart:val('#insPromoStart').trim(),promoEnd:val('#insPromoEnd').trim()},
   insuredTitle:val('#insInsuredTitle').trim()||null,target:val('#insTarget').trim()||null,advantage:val('#insAdvantage').trim()||null};
 };
 const payload=c=>JSON.stringify({profile:c,rows:c.rows,proposal:c.proposal||null,cfg:{...deckCfg(),showYears:Array.isArray(c.showYears)&&c.showYears.length?c.showYears:c.rows.map(r=>Number(r[0]))}});
 const badge=st=>({pass:'✅',warn:'⚠️',fail:'❌'}[st]||'•');
 const renderChecks=data=>{
  const rows=data.checks.map(x=>`<tr><td>${badge(x.status)}</td><td><b>${esc(x.name)}</b><br><small>${esc(x.detail)}</small>${x.expected!==undefined?`<br><small>應為 ${esc(x.expected)}／實得 ${esc(x.actual)}</small>`:''}${x.source?`<br><small>來源：${esc(x.source)}</small>`:''}</td></tr>`).join('');
  const w=data.withdrawal;
  return `<h3>IRR 驗證結果：${data.summary.pass} 通過 · ${data.summary.warn} 提示 · ${data.summary.fail} 失敗</h3>
   <table class="insurance-table"><thead><tr><th></th><th>檢查項</th></tr></thead><tbody>${rows}</tbody></table>
   ${w?`<p class="tiny">提取方案：${w.startAge}–${w.endAge}歲每年 ${money(w.annual)} ×${w.count}年，合共提取 ${money(w.totalWithdrawn)}；${money(w.residual)} 期末剩餘；合計 ${money(w.grandTotal)}＝已繳保費的 ${w.multiple.toFixed(2)} 倍；IRR ${(w.rate*100).toFixed(2)}%。</p>`:''}
   <p class="tiny">每個數字都用第二種方法重算一次並回代 NPV(r)=0；與計劃書自身「預期退保發還總額摘要」對不上的會直接判失敗。</p>`;
 };
 const verifyPayload=async c=>{const resp=await fetch('/api/verify-irr',{method:'POST',headers:{'Content-Type':'application/json'},body:payload(c)});if(!resp.ok){const t=await resp.text();throw new Error(t||('HTTP '+resp.status));}return resp.json();};
 const render=()=>{const out=document.querySelector('#insuranceOutput');try{if([...document.querySelectorAll('#insuranceForm input[required]')].some(e=>!e.value.trim()))throw Error('請補齊產品、年齡、保費、供款年數、徵費及匯率');const c=get(), rows=calculate(c);last={c,rows};document.querySelector('#insError').textContent='';out.innerHTML=`<span class="tag">計算完成 · 可編輯 PPTX</span><h2>${esc(c.product)}</h2><p>${c.age}歲投保 · ${c.years===1?'整付保費':c.years+'年供款'} · 匯率 ${c.fx}</p><div class="insurance-live-chart">${chartSvg(c,rows)}</div><p class="tiny">折線圖與下表同步計算；圖中年度按實際間距排列。</p><div class="insurance-table-wrap"><table class="insurance-table"><thead><tr><th>保單年末</th><th>美元</th><th>人民幣</th><th>年化IRR</th></tr></thead><tbody>${rows.map(r=>`<tr><td>${r.year}年<br><small>${r.age}歲</small></td><td>${money(r.usd)}</td><td>${money(r.rmb)}</td><td>${(r.rate*100).toFixed(2)}%</td></tr>`).join('')}</tbody></table></div><p class="tiny">退保總額可能含非保證分紅。IRR ${c.includeLevy?'已':'未'}計入首期保費徵費，並非保證利率；各行為獨立退保情景。</p><p class="tiny">來源：${esc(c.source)}</p><div class="ppt-preflight"><b>生成前安全檢查</b><span>下載時會先完成雙算法 IRR、NPV 回代、退保總額及計劃書摘要對帳；任何失敗都會停止出稿。</span></div><button class="primary" id="downloadInsurance">校驗並下載完整 PPTX ↓</button> <button class="primary secondary" id="verifyIrr">只查看校驗結果</button> <button class="primary secondary" id="downloadCalcDeck">下載計算版（僅表格＋IRR圖）↓</button> <button class="primary secondary" id="downloadCalculation">下載計算明細 CSV ↓</button><p id="insuranceDownloadStatus" role="status"></p><div id="irrVerifyResult" role="status"></div><details><summary>查看退保價值組成</summary>${rows.map(r=>`<p>${r.year}年：${r.guaranteed===null?"未提供保證／非保證拆分，合計 ":"保證 "+money(r.guaranteed)+" + 非保證 "+money(r.bonus)+" = "}${money(r.usd)} 美元</p>`).join('')}</details>`;
 document.querySelector('#downloadInsurance').onclick=async()=>{const b=document.querySelector('#downloadInsurance'),notice=document.querySelector('#insuranceDownloadStatus'),box=document.querySelector('#irrVerifyResult');b.disabled=true;notice.textContent='第1步／2：正在完成生成前校驗…';try{const verified=await verifyPayload(c);box.innerHTML=renderChecks(verified);if(verified.summary.fail)throw new Error(`有 ${verified.summary.fail} 項校驗失敗，已停止出稿`);notice.textContent='第2步／2：校驗通過，正在生成完整11頁可編輯 PPTX…';const resp=await fetch('/api/ppt-from-template',{method:'POST',headers:{'Content-Type':'application/json'},body:payload(c)});if(!resp.ok){const t=await resp.text();throw new Error(t||('HTTP '+resp.status));}const blob=await resp.blob();const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=c.product.replace(/[\\/:*?"<>|]/g,'_')+'_概览.pptx';a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);notice.textContent=`已通過 ${verified.summary.pass} 項校驗並下載完整11頁可編輯 PPTX；${verified.summary.warn} 項提示請人工覆核。`;}catch(e){notice.textContent='未能出稿：'+e.message;}finally{b.disabled=false;}};
 document.querySelector('#verifyIrr').onclick=async()=>{const b=document.querySelector('#verifyIrr'),box=document.querySelector('#irrVerifyResult');b.disabled=true;box.textContent='正在用第二種方法重算…';try{box.innerHTML=renderChecks(await verifyPayload(c));}catch(e){box.textContent='驗證失敗：'+e.message;}finally{b.disabled=false;}};
 document.querySelector('#downloadCalcDeck').onclick=async()=>{const b=document.querySelector('#downloadCalcDeck'),notice=document.querySelector('#insuranceDownloadStatus');b.disabled=true;try{await createDeck(window.PptxGenJS,c,rows).writeFile({fileName:c.product.replace(/[\\/:*?"<>|]/g,'_')+'_計算版.pptx'});notice.textContent='已下載計算版 PPT（pptxgenjs 生成，僅表格＋IRR圖）。';}catch(e){notice.textContent='下載失敗：'+e.message;}finally{b.disabled=false;}};
 document.querySelector('#downloadCalculation').onclick=()=>{const lines=[['保單年數','到達年齡','保證美元','非保證美元','總值美元','匯率','總值人民幣','IRR','現金流(t=0起)'],...rows.map(r=>[r.year,r.age,r.guaranteed,r.bonus,r.usd,c.fx,r.rmb,r.rate,r.flows.join(';')])];const blob=new Blob(['\uFEFF'+lines.map(r=>r.join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'});const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='退保價值與IRR計算明細.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
 }catch(e){last=null;document.querySelector('#insError').textContent=e.message;out.innerHTML='<h2>資料待補充</h2><p>請修正左側資料後重新計算。</p>';}};
 document.querySelector('#insuranceForm').onsubmit=e=>{e.preventDefault();render();};
 document.querySelector('#insuranceForm').oninput=render;
 const apply=c=>{profileExtra=Object.fromEntries(Object.entries(c||{}).filter(([k])=>!['product','age','premium','years','levy','includeLevy','fx','source','rows'].includes(k)));for(const [id,k]of fields)document.getElementById(id).value=c[k]??'';document.querySelector('#insIncludeLevy').checked=Boolean(c.includeLevy);document.querySelector('#insRows').value=c.rows?.map(r=>r.join(',')).join('\n')??'';render();};
 document.querySelector('#loadPolicyExample').onclick=()=>apply(example);
 bindUpload({apply,clear:()=>apply({}),get,render});
 document.querySelector('#calcCustomIrr').onclick=()=>{try{const parts=document.querySelector('#customFlows').value.trim().split(/[,，\n]/);if(parts.length>1001||parts.some(x=>!x.trim()))throw Error('請填寫完整現金流，空白年度填0');const r=irr(parts.map(Number));document.querySelector('#customIrrResult').textContent=`年化 IRR：${(r*100).toFixed(4)}%（等間隔年度）`;}catch(e){document.querySelector('#customIrrResult').textContent=e.message;}};
 document.querySelector('#calcPrepay').onclick=()=>{try{const rows=prepaidInterest(Number(document.querySelector('#insPremium').value),Number(document.querySelector('#prepayRate').value)/100);document.querySelector('#prepayResult').textContent=rows.map((r,i)=>`第${i+1}年利息 ${r.earned.toFixed(2)}`).join('；')+`；總利息 ${rows[3].total.toFixed(2)} 美元。僅為公式試算。`;}catch(e){document.querySelector('#prepayResult').textContent=e.message;}};
 render();
}
