'use strict';
// Tiny, uncompressed OOXML export for this report. No macros, formulas or external links.
const QualityWorkbook = (() => {
  const encoder=new TextEncoder();
  function crc32(data) {
    let crc=-1;
    for (const byte of data) {
      crc^=byte;
      for (let bit=0;bit<8;bit++) crc=(crc>>>1)^((crc&1)?0xedb88320:0);
    }
    return (crc^-1)>>>0;
  }
  const u16 = n => [n&255,(n>>>8)&255];
  const u32 = n => [...u16(n),...u16(n>>>16)];
  function pack(files) {
    const parts=[], directory=[];
    let offset=0;
    for (const [path,xml] of Object.entries(files)) {
      const name=encoder.encode(path), bytes=encoder.encode(xml);
      const meta=[...u16(20),...u16(0),...u16(0),...u16(0),...u16(33),...u32(crc32(bytes)),
        ...u32(bytes.length),...u32(bytes.length),...u16(name.length),...u16(0)];
      const local=Uint8Array.from([80,75,3,4,...meta,...name]);
      parts.push(local,bytes);
      directory.push(80,75,1,2,...u16(20),...meta,...u16(0),...u16(0),...u16(0),...u32(0),...u32(offset),...name);
      offset+=local.length+bytes.length;
    }
    const count=Object.keys(files).length;
    const end=[80,75,5,6,...u16(0),...u16(0),...u16(count),...u16(count),...u32(directory.length),...u32(offset),...u16(0)];
    return new Blob([...parts,Uint8Array.from(directory),Uint8Array.from(end)],
      {type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'});
  }
  const escape = text => String(text).replace(/[\x00-\x08\x0B\x0C\x0E-\x1F\uFFFE\uFFFF]/g,'�')
    .replace(/_x[0-9a-f]{4}_/gi,m=>'_x005F_'+m.slice(1))
    .replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
  const ns='http://schemas.openxmlformats.org/spreadsheetml/2006/main';
  const rel='http://schemas.openxmlformats.org/officeDocument/2006/relationships';
  const relStart='<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">';
  function sheet(rows) {
    const widths=rows[0].map((_,i)=>'<col min="'+(i+1)+'" max="'+(i+1)+'" width="'+(rows[0].length<=3?50:26)+'" customWidth="1"/>');
    const lines=rows.map((row,i)=>'<row r="'+(i+1)+'">'+row.map((x,j)=>{
      const pos=String.fromCharCode(65+j)+(i+1);
      if (x==null) return '<c r="'+pos+'"/>';
      if (Number.isFinite(x)) return '<c r="'+pos+'"><v>'+x+'</v></c>';
      return '<c r="'+pos+'" t="inlineStr"><is><t xml:space="preserve">'+escape(x)+'</t></is></c>';
    }).join('')+'</row>');
    return '<worksheet xmlns="'+ns+'"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>'+
      widths.join('')+'</cols><sheetData>'+lines.join('')+'</sheetData></worksheet>';
  }
  function build(tables) {
    const files={};
    let types='<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>';
    let sheets='', links=relStart;
    files['_rels/.rels']=relStart+'<Relationship Id="rId1" Type="'+rel+'/officeDocument" Target="xl/workbook.xml"/></Relationships>';
    Object.entries(tables).forEach(([title,rows],index)=>{
      const i=index+1, path='worksheets/sheet'+i+'.xml';
      if (rows.some(row=>row.length>26)) throw Error('Too many columns');
      files['xl/'+path]=sheet(rows);
      types+='<Override PartName="/xl/'+path+'" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>';
      sheets+='<sheet name="'+escape(title)+'" sheetId="'+i+'" r:id="rId'+i+'"/>';
      links+='<Relationship Id="rId'+i+'" Type="'+rel+'/worksheet" Target="'+path+'"/>';
    });
    files['[Content_Types].xml']=types+'</Types>';
    files['xl/workbook.xml']='<workbook xmlns="'+ns+'" xmlns:r="'+rel+'"><sheets>'+sheets+'</sheets></workbook>';
    files['xl/_rels/workbook.xml.rels']=links+'</Relationships>';
    return pack(files);
  }
  return {build};
})();
if(typeof module!=='undefined')module.exports=QualityWorkbook;
