const number = (key, label, value, min, max) => ({key, label, value, type:'number', min, max});
const input = (key, label, extra = {}) => ({key, label, ...extra});
const select = (key, label, choices) => ({key, label, choices});
const pages = (label = 'Pages') => input('pages', label, {hint:'Example: 1, 3-5. Leave blank for all pages.'});
const position = () => select('position', 'Position', [['bottom-center','Bottom center'],['bottom-right','Bottom right'],['bottom-left','Bottom left'],['top-center','Top center'],['center','Center']]);
const image = '.jpg,.jpeg,.png,.webp,.tif,.tiff,.bmp';
const office = '.docx,.doc,.odt,.xlsx,.xls,.ods,.pptx,.ppt,.odp';
const sourceCode = '.md,.markdown,.mdx,.txt,.py,.js,.mjs,.ts,.tsx,.jsx,.css,.scss,.json,.yaml,.yml,.toml,.sql,.sh,.ps1,.java,.c,.h,.cpp,.hpp,.cs,.go,.rs,.rb,.php,.xml,.ini,.diff';

export const groups = [
  ['organize','Organize','layers'], ['convert','Convert','repeat'], ['edit','Edit','pen'],
  ['optimize','Optimize','compress'], ['secure','Secure','shield'], ['extract','Read & extract','scan']
];

export const tools = [
  ['merge','Merge PDF','Combine multiple PDFs in any order.','organize','merge',{min:2,max:30}],
  ['organize','Organize PDF','Reorder, duplicate, remove, or combine selected pages.','organize','layers',{max:12,order:true,help:'Add PDFs, then arrange their pages. Use the controls to move, duplicate, or remove a page.'}],
  ['split-extract','Split & Extract','Split into ranges, extract specific pages, or remove pages.','organize','split',{
    fields:[
      select('mode','Action',[['split','Split into separate PDFs'],['extract','Extract selected pages'],['remove','Remove selected pages']]),
      input('ranges','Pages or ranges',{hint:'Example: 1-3, 4-6 for split, or 1, 3-5 for extract/remove. Leave blank when splitting into one file per page.'})
    ],
    resolveTarget: (options) => {
      if (options.mode !== 'split') options.pages = options.ranges;
      return options.mode || 'split';
    }
  }],
  ['rotate','Rotate PDF','Turn selected pages by 90, 180, or 270 degrees.','organize','rotate',{fields:[pages(),select('angle','Clockwise rotation',[['90','90°'],['180','180°'],['270','270°']])]}],
  ['pdf-office','PDF to Office','Convert a PDF into an editable Word, Excel, or PowerPoint file.','convert','word',{
    fields:[
      select('format','Output format',[['pdf-word','Word (.docx)'],['pdf-excel','Excel (.xlsx)'],['pdf-powerpoint','PowerPoint (.pptx)']]),
      select('layout','PowerPoint slide mode',[['editable','Editable text and images'],['visual','Full-page image']])
    ],
    resolveTarget: (options) => options.format || 'pdf-word'
  }],
  ['office-pdf','Office to PDF','Convert Word, Excel, or PowerPoint files into PDF.','convert','slides',{
    accept:office,
    resolveTarget: (_options, files) => {
      const name = (files[0]?.file?.name || '').toLowerCase();
      if (/\.(xlsx?|ods)$/.test(name)) return 'excel-pdf';
      if (/\.(pptx?|odp)$/.test(name)) return 'powerpoint-pdf';
      return 'word-pdf';
    }
  }],
  ['image-pdf','Images & Scan to PDF','Make a PDF from JPG, PNG, WebP, TIFF, or camera captures.','convert','image',{accept:image,max:30,camera:true,fields:[select('orientation','Paper orientation',[['auto','Match images'],['portrait','Portrait'],['landscape','Landscape']]),number('margin','Margin (pt)',0,0,100)]}],
  ['pdf-jpg','PDF to JPG','Render PDF pages or extract embedded images.','convert','image',{fields:[select('mode','Image source',[['pages','Render pages'],['images','Extract embedded images']]),number('dpi','Resolution (DPI)',150,72,300)]}],
  ['markdown-pdf','Markdown & Code to PDF','Generate a styled PDF from Markdown files, pasted text, or source code.','convert','fileCode',{accept:sourceCode,min:0,sourceEditor:true,fields:[select('mode','Content format',[['auto','Auto-detect'],['markdown','Markdown document'],['code','Source code']]),select('theme','PDF theme',[['clean','Clean Paper'],['editorial','Editorial Serif'],['dark','Dark Slate']]),select('page_size','Page size',[['A4','A4'],['Letter','US Letter']]),select('line_numbers','Code line numbers',[['yes','Show line numbers'],['no','Hide line numbers']]),input('title','Document title',{placeholder:'Optional header title',max:120})],help:'Drop a Markdown or code file, or write directly in the editor.'}],
  ['edit','Edit PDF','Edit text directly on the page or add text, images, shapes, and notes.','edit','pen',{canvas:true}],
  ['crop','Crop PDF','Trim page margins or select an area to keep.','edit','crop',{canvas:true,fields:[select('scope','Apply crop to',[['current','Selected page'],['all','All pages']])]}],
  ['numbers','Page numbers','Number PDF pages with your choice of position.','edit','hash',{fields:[pages(),number('start','Start at',1,0,9999),number('size','Text size (pt)',12,6,72),position()]}],
  ['watermark','Watermark PDF','Stamp text or an image across selected pages.','edit','stamp',{fields:[input('text','Watermark text',{value:'Confidential',max:150}),input('image','Watermark image',{type:'image'}),pages(),position(),number('size','Text size (pt)',28,6,100),number('opacity','Opacity (%)',30,1,100)]}],
  ['forms','PDF forms','Create fillable fields or fill an existing form.','edit','form',{canvas:true,help:'Add fields manually, detect underlined blanks, or fill existing fields.'}],
  ['compress','Compress PDF','Reduce file size with a choice of quality levels.','optimize','compress',{fields:[select('level','Compression',[['balanced','Balanced'],['lossless','Lossless'],['small','Smallest file']])]}],
  ['repair','Repair PDF','Rebuild the structure of a readable but damaged PDF.','optimize','wrench',{}],
  ['protect-unlock','Protect & Unlock','Encrypt a PDF with a password or remove existing encryption.','secure','lock',{
    fields:[
      select('mode','Action',[['protect','Lock with password'],['unlock','Unlock with password']]),
      input('password','Password',{type:'password',required:true,max:100})
    ],
    resolveTarget: (options) => options.mode || 'protect'
  }],
  ['sign','Sign PDF','Place a visible signature or sign with a certificate.','secure','signature',{canvas:true,help:'Place a typed or drawn signature on a page. Add a PKCS#12 certificate to apply a digital signature.'}],
  ['redact','Redact PDF','Remove text or selected areas from the exported PDF.','secure','erase',{canvas:true,fields:[input('text','Text to find',{hint:'All matches across the PDF are removed. You can also mark areas manually.'})]}],
  ['compare','Compare PDFs','Review pages side by side and export a difference report.','secure','compare',{min:2,max:2,compare:true}],
  ['markdown','PDF to Markdown','Extract headings, paragraphs, and tables.','extract','code',{}],
  ['summarize','Summarize PDF','Extract key sentences from a document.','extract','list',{fields:[number('length','Key sentences',6,3,20)]}],
  ['workflow','Workflows','Run a saved sequence of PDF tools on one file.','workflow','flow',{}],
].map(([id, title, description, group, icon, options]) => ({id,title,description,group,icon,min:1,max:1,accept:'.pdf',...options}));

export const workflows = [
  ['compress','Compress PDF'], ['repair','Repair PDF'],
  ['rotate','Rotate PDF 90°'], ['numbers','Add page numbers'],
];
