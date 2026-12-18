const number = (key, label, value, min, max) => ({key, label, value, type:'number', min, max});
const input = (key, label, extra = {}) => ({key, label, ...extra});
const select = (key, label, choices) => ({key, label, choices});
const pages = (label = 'Pages') => input('pages', label, {hint:'Example: 1, 3-5. Leave blank for all pages.'});
const position = () => select('position', 'Position', [['bottom-center','Bottom center'],['bottom-right','Bottom right'],['bottom-left','Bottom left'],['top-center','Top center'],['center','Center']]);
const image = '.jpg,.jpeg,.png,.webp,.tif,.tiff,.bmp';
const sourceCode = '.md,.markdown,.mdx,.txt,.py,.js,.mjs,.ts,.tsx,.jsx,.css,.scss,.json,.yaml,.yml,.toml,.sql,.sh,.ps1,.java,.c,.h,.cpp,.hpp,.cs,.go,.rs,.rb,.php,.xml,.ini,.diff';

export const groups = [
  ['organize','Organize','layers'], ['convert','Convert','repeat'], ['edit','Edit','pen'],
  ['optimize','Optimize','compress'], ['secure','Secure','shield'], ['extract','Read & extract','scan']
];

export const tools = [
  ['merge','Merge PDF','Combine multiple PDFs in any order.','organize','merge',{min:2,max:30}],
  ['split','Split PDF','Separate a document into smaller PDFs.','organize','split',{fields:[input('ranges','Page ranges', {hint:'Use commas between output files, for example 1-3, 4-6. Leave blank for one file per page.'})]}],
  ['compress','Compress PDF','Reduce file size with a choice of quality levels.','optimize','compress',{fields:[select('level','Compression',[['balanced','Balanced'],['lossless','Lossless'],['small','Smallest file']])]}],
  ['pdf-word','PDF to Word','Turn PDF content into an editable Word document.','convert','word',{fields:[select('ocr','Scanned pages',[['no','Use existing text'],['yes','Recognize English text']])]}],
  ['pdf-excel','PDF to Excel','Extract tables and text into a spreadsheet.','convert','table',{fields:[select('ocr','Scanned pages',[['no','Use existing text'],['yes','Recognize English text']])]}],
  ['pdf-powerpoint','PDF to PowerPoint','Create slides from pages with editable text or full-page images.','convert','slides',{fields:[select('layout','Slide content',[['editable','Editable text and images'],['visual','Full-page image']]),select('ocr','Scanned pages',[['no','Use existing text'],['yes','Recognize English text']])]}],
  ['edit','Edit PDF','Edit text directly on the page or add text, images, shapes, and notes.','edit','pen',{canvas:true}],
  ['organize','Organize PDF','Reorder, duplicate, remove, or combine selected pages.','organize','layers',{max:12,order:true,help:'Add PDFs, then arrange their pages. Use the controls to move, duplicate, or remove a page.'}],
  ['rotate','Rotate PDF','Turn selected pages by 90, 180, or 270 degrees.','organize','rotate',{fields:[pages(),select('angle','Clockwise rotation',[['90','90°'],['180','180°'],['270','270°']])]}],
  ['extract','Extract pages','Save selected pages as a new PDF.','organize','pages',{fields:[input('pages','Pages to keep',{required:true,hint:'Example: 1, 3-5.'})]}],
  ['remove','Remove pages','Remove selected pages and keep the rest.','organize','trash',{fields:[input('pages','Pages to remove',{required:true,hint:'Example: 2, 4-6.'})]}],
  ['scan','Scan to PDF','Turn camera captures into a PDF you can share.','organize','scan',{accept:image,max:30,camera:true,fields:[select('orientation','Paper orientation',[['auto','Match images'],['portrait','Portrait'],['landscape','Landscape']])]}],
  ['word-pdf','Word to PDF','Convert a Word document to a PDF.','convert','word',{accept:'.docx,.doc,.odt'}],
  ['excel-pdf','Excel to PDF','Convert a spreadsheet into printable pages.','convert','table',{accept:'.xlsx,.xls,.ods'}],
  ['powerpoint-pdf','PowerPoint to PDF','Save your slides in a single PDF.','convert','slides',{accept:'.pptx,.ppt,.odp'}],
  ['image-pdf','Images to PDF','Make a PDF from JPG, PNG, WebP, or TIFF images.','convert','image',{accept:image,max:30,fields:[select('orientation','Paper orientation',[['auto','Match images'],['portrait','Portrait'],['landscape','Landscape']]),number('margin','Margin (pt)',0,0,100)]}],
  ['pdf-jpg','PDF to JPG','Render PDF pages or extract embedded images.','convert','image',{fields:[select('mode','Image source',[['pages','Render pages'],['images','Extract embedded images']]),number('dpi','Resolution (DPI)',150,72,300)]}],
  ['html-pdf','HTML to PDF','Print an HTML file or a public web page to PDF.','convert','code',{accept:'.html,.htm',min:0,fields:[input('url','Public web address',{type:'url',placeholder:'https://example.com',hint:'Enter a web address or add an HTML file.'})]}],
  ['markdown-pdf','Markdown & Code to PDF','Generate a styled PDF from Markdown files, pasted text, or source code.','convert','fileCode',{accept:sourceCode,min:0,sourceEditor:true,fields:[select('mode','Content format',[['auto','Auto-detect'],['markdown','Markdown document'],['code','Source code']]),select('theme','PDF theme',[['clean','Clean Paper'],['editorial','Editorial Serif'],['dark','Dark Slate']]),select('page_size','Page size',[['A4','A4'],['Letter','US Letter']]),select('line_numbers','Code line numbers',[['yes','Show line numbers'],['no','Hide line numbers']]),input('title','Document title',{placeholder:'Optional header title',max:120})],help:'Drop a Markdown or code file, or write directly in the editor.'}],
  ['pdfa','PDF to PDF/A','Create a PDF/A-2b file for visual archiving.','convert','archive',{help:'Archive pages are rendered as images. The resulting text layer is flattened.'}],
  ['crop','Crop PDF','Trim page margins or select an area to keep.','edit','crop',{canvas:true,fields:[select('scope','Apply crop to',[['current','Selected page'],['all','All pages']])]}],
  ['numbers','Page numbers','Number PDF pages with your choice of position.','edit','hash',{fields:[pages(),number('start','Start at',1,0,9999),number('size','Text size (pt)',12,6,72),position()]}],
  ['watermark','Watermark PDF','Stamp text or an image across selected pages.','edit','stamp',{fields:[input('text','Watermark text',{value:'Confidential',max:150}),input('image','Watermark image',{type:'image'}),pages(),position(),number('size','Text size (pt)',28,6,100),number('opacity','Opacity (%)',30,1,100)]}],
  ['forms','PDF forms','Create fillable fields or fill an existing form.','edit','form',{canvas:true,help:'Add fields manually, detect underlined blanks, or fill existing fields.'}],
  ['repair','Repair PDF','Rebuild the structure of a readable but damaged PDF.','optimize','wrench',{}],
  ['ocr','OCR PDF','Make scanned pages searchable and selectable.','optimize','scan',{fields:[pages(),select('language','Recognition language',[['eng','English'],['deu','German'],['fra','French'],['hin','Hindi'],['spa','Spanish']])]}],
  ['protect','Protect PDF','Encrypt a PDF with an opening password.','secure','lock',{fields:[input('password','New password',{type:'password',required:true,max:100})]}],
  ['unlock','Unlock PDF','Remove encryption using the current password.','secure','key',{fields:[input('password','Current password',{type:'password'})]}],
  ['sign','Sign PDF','Place a visible signature or sign with a certificate.','secure','signature',{canvas:true,help:'Place a typed or drawn signature on a page. Add a PKCS#12 certificate to apply a digital signature.'}],
  ['redact','Redact PDF','Remove text or selected areas from the exported PDF.','secure','erase',{canvas:true,fields:[input('text','Text to find',{hint:'All matches across the PDF are removed. You can also mark areas manually.'})]}],
  ['compare','Compare PDFs','Review pages side by side and export a difference report.','secure','compare',{min:2,max:2,compare:true}],
  ['markdown','PDF to Markdown','Extract headings, paragraphs, and tables.','extract','code',{fields:[select('ocr','Scanned pages',[['no','Use existing text'],['yes','Recognize English text']])]}],
  ['summarize','Summarize PDF','Extract key sentences from a document.','extract','list',{fields:[number('length','Key sentences',6,3,20)]}],
  ['translate','Translate PDF','Translate document text with a local Ollama model.','extract','language',{fields:[select('language','Translate to',[['English','English'],['Spanish','Spanish'],['French','French'],['German','German'],['Hindi','Hindi'],['Japanese','Japanese'],['Arabic','Arabic']])],help:'Requires a local Ollama model. Download the translation as a Word document.'}],
  ['workflow','Workflows','Run a saved sequence of PDF tools on one file.','workflow','flow',{}],
].map(([id, title, description, group, icon, options]) => ({id,title,description,group,icon,min:1,max:1,accept:'.pdf',...options}));

export const workflows = [
  ['compress','Compress PDF'], ['repair','Repair PDF'], ['ocr','OCR PDF'],
  ['rotate','Rotate PDF 90°'], ['numbers','Add page numbers'],
];
