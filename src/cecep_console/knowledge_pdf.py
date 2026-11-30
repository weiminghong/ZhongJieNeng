"""Offline extraction using an already installed server OCR environment only."""
import base64,io,json,os,subprocess,sys,tempfile
from pathlib import Path


def extract(raw,reader):
    pages=[];selected=[]
    for number,page in enumerate(reader.pages,1):
        text=(page.extract_text() or '').encode('utf-16','surrogatepass').decode('utf-16')
        if not text.strip():selected.append(number)
        pages.append(dict(page=number,text=text,method='native_text' if text.strip() else 'unrecognized',confidence=None))
    configured=os.environ.get('CECEP_KNOWLEDGE_OCR_PYTHON','')
    executable=Path(configured) if configured else Path(__file__).resolve().parents[2]/'runtime/tools/ocr-venv/bin/python'
    if selected and executable.is_file():
        try:
            task=dict(content_base64=base64.b64encode(raw).decode(),pages=selected)
            r=subprocess.run([str(executable),str(Path(__file__).resolve()),'--worker'],input=json.dumps(task),capture_output=True,text=True,encoding='utf-8',timeout=180,env={**os.environ,'OMP_NUM_THREADS':'2','OPENBLAS_NUM_THREADS':'2'})
            if r.returncode:raise ValueError('识别器执行失败')
            recognized=json.loads(r.stdout)
            if [p['page'] for p in recognized]!=selected:raise ValueError('识别页码不匹配')
            for p in recognized:
                if p['method']!='ocr' or not isinstance(p['confidence'],(int,float)) or not 0<=p['confidence']<=1 or not isinstance(p['text'],str) or len(p['text'])>100000:raise ValueError('识别结果校验失败')
                pages[p['page']-1]=p
        except (OSError,ValueError,KeyError,TypeError,subprocess.TimeoutExpired):
            # Preserve native pages and report incomplete; never fabricate text.
            pass
    return pages


def worker():
    from rapidocr_onnxruntime import RapidOCR
    from PIL import Image
    task=json.load(sys.stdin);raw=base64.b64decode(task['content_base64'],validate=True)
    if len(raw)>8388608 or not raw.startswith(b'%PDF'):raise ValueError('Invalid original')
    selected=task['pages']
    if len(selected)>200 or any(type(n)!=int or not 1<=n<=200 for n in selected):raise ValueError('Invalid page selection')
    # RapidOCR ships these ONNX assets in its installed package; no model hub call.
    engine=RapidOCR(intra_op_num_threads=2,inter_op_num_threads=2)
    root=Path(__file__).resolve().parents[2]/'runtime/tmp';root.mkdir(parents=True,exist_ok=True)
    pages=[]
    with tempfile.TemporaryDirectory(dir=root) as temp:
        base=Path(temp);original=base/'original.pdf';original.write_bytes(raw)
        for number in selected:
            picture=base/('page-'+str(number))
            subprocess.run(['pdftoppm','-f',str(number),'-l',str(number),'-singlefile','-r','150','-png',str(original),str(picture)],check=True,capture_output=True,timeout=35)
            picture=picture.with_suffix('.png')
            with Image.open(picture) as img:
                if img.width*img.height>25000000:raise ValueError('Page too large')
            lines,_=engine(str(picture));lines=lines or []
            text='\n'.join(str(line[1]) for line in lines)
            confidence=sum(float(line[2])*len(str(line[1])) for line in lines)/max(1,sum(len(str(line[1])) for line in lines))
            pages.append(dict(page=number,text=text,method='ocr',confidence=confidence))
    print(json.dumps(pages,ensure_ascii=False))


if __name__=='__main__' and sys.argv[1:]==['--worker']:worker()
