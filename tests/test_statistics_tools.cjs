const {test}=require('node:test');
const assert=require('node:assert/strict');
const t=require('../public-statistics/statistics-tools.js');
test('CSV preserves BOM, commas, escaped quotes and embedded newlines',()=>{
 assert.deepEqual(t.parseCSV('\uFEFF지역,값\r\n"대구,경북","1,200"\r\n"두""번째\n행",0'),{columns:['지역','값'],rows:[['대구,경북','1,200'],['두"번째\n행','0']]});
});
test('Malformed CSV rejected without silent truncation',()=>{
 for(const raw of ['a,b\n1','a,a\n1,2','a,b\n"bad,2','a,b\n"x"y,2','a,b\n1,2,3'])assert.throws(()=>t.parseCSV(raw));
});
test('Missing, malformed numeric values and zero are distinguished',()=>{
 assert.deepEqual(t.summary([[''],['0'],['1,000'],['1,2'],['NaN'],['-4']],0),{count:3,missing:1,invalid:2,min:-4,max:1000,mean:332});
 assert.equal(t.numeric('1e9'),null);assert.equal(t.numeric('Infinity'),null);
});
test('Spreadsheet formula injection protected while CSV quoting roundtrips',()=>{
 const out=t.csv([['name','value'],['=1+1','a,"b"'],[' \t@x','3']]);
 const parsed=t.parseCSV(out);assert.equal(parsed.rows[0][0],"'=1+1");assert.equal(parsed.rows[0][1],'a,"b"');assert.equal(parsed.rows[1][0],"' \t@x");
});
test('Synthetic data reproducible and independent of actual regions',()=>{
 assert.deepEqual(t.simulate(42,1000,20),t.simulate(42,1000,20));assert.notDeepEqual(t.simulate(42,1000,20),t.simulate(43,1000,20));
 assert.ok(t.simulate(2,1000,0).rows.every(r=>r[1]==='1000'));assert.throws(()=>t.simulate(42,-1,0));
});

test('CSV download fallback retains exact data without Blob URL support',()=>{
 const rows=[['지역','값'],['가상','1,200']];
 const href=t.csvURL(rows,{},undefined);
 assert.equal(decodeURIComponent(href.split(',').slice(1).join(',')),t.csv(rows));
 let created=false;
 assert.equal(t.csvURL(rows,{createObjectURL:b=>{created=!!b;return 'blob:test';}},Blob),'blob:test');assert.equal(created,true);
});

test('export and direct re-import preserve the signed numeric sample',()=>{
 const rows=[['A','-4'],['B','+3'],['C','0'],['D','1,000'],['E',''],['F','na']];
 const expected={count:4,missing:1,invalid:1,min:-4,max:1000,mean:249.75};
 const parsed=t.parseCSV(t.csv([['id','value'],...rows]));
 assert.deepEqual(parsed.rows,rows);
 assert.deepEqual(t.summary(rows,1),expected);
 assert.deepEqual(t.summary(parsed.rows,1),expected);
});

test('only plain finite signed decimals are numeric, never expressions',()=>{
 const values=['-1,234.50',' +2.5 ','-0','+0001'];
 const texts=['=1+2','+2+3','-2+3','@x',' \t=2','+1,2','-2e9',"'"+'-4','+'+'9'.repeat(309)];
 const {rows}=t.parseCSV(t.csv([['v'],...values.concat(texts).map(v=>[v])]));
 assert.deepEqual(rows.slice(0,values.length).map(([v])=>t.numeric(v)),[-1234.5,2.5,-0,1]);
 for (const [i,raw] of texts.entries()) {
   const v=rows[i+values.length][0];
   assert.equal(v,raw.startsWith("'")?raw:"'"+raw);
   assert.equal(t.numeric(v),null);
 }
});

test('means stay finite when intermediate sums overflow in either direction',()=>{
 const big='1'+'0'.repeat(308), neg='-'+big;
 const mean=(...cells)=>t.summary(cells.map(v=>[v]),0).mean;
 assert.equal(mean(big,big,'','bad'),1e308);
 assert.equal(mean(neg,neg),-1e308);
 assert.equal(mean(big,big,neg,neg),0);
 assert.ok(Math.abs(mean(big,big,neg)/1e308-1/3)<1e-15);
 assert.equal(mean('','bad'),null);
 assert.equal(mean('0','0'),0);
});

test('opposite large values retain the small residual across orders and CSV export',()=>{
 const h='1'+'0'.repeat(308), neg='-'+h;
 for(const values of [[h,'1',neg],[h,h,'1',neg,neg],['1',neg,h,neg,h],[neg,neg,'1',h,h]]){
   const {rows}=t.parseCSV(t.csv([['value'],...values.map(v=>[v])]));
   assert.equal(t.summary(rows,0).mean,1/values.length);
 }
 const largest='17976931348623157'+'0'.repeat(292);
 assert.equal(t.summary(Array(7).fill([largest]),0).mean,Number.MAX_VALUE);
});

test('ambiguous decimal commas never become large numbers',()=>{
 const cells=['0,125','-0,001','00,200','1,000','-12,345.50','0.125'];
 const expected=[null,null,null,1000,-12345.5,0.125];
 assert.deepEqual(cells.map(t.numeric),expected);
 const {rows}=t.parseCSV(t.csv([['v'],...cells.map(v=>[v])]));
 assert.deepEqual(rows.map(([v])=>t.numeric(v)),expected);
 assert.equal(rows[1][0],"'-0,001");
});
