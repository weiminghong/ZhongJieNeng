"""Standard CSV/XLSX adapters with human headers, bounded parsing and real validation."""
import csv,io,json,zipfile
from pathlib import Path
from . import operating_store as ledger

HEADERS={
 'contract':{'时段开始':'start','时段结束':'end','交割电量MWh':'quantity_mwh','文件内参考价元每MWh':'reference_price'},
 'bid':{'时段开始':'start','时段结束':'end','申报电量MWh':'quantity_mwh','申报价元每MWh':'price_yuan_mwh','报价段':'segment'},
 'clearing':{'时段开始':'start','时段结束':'end','出清电量MWh':'quantity_mwh','出清价元每MWh':'price_yuan_mwh'},
 'meter':{'时段开始':'start','时段结束':'end','上网电量MWh':'export_mwh','反向电量MWh':'import_mwh'},
 'reference':{'时段开始':'start','时段结束':'end','参考价元每MWh':'price_yuan_mwh'},
 'bill':{'账单行号':'line_ref','费用项目':'component','金额元':'amount_yuan','所属业务月份':'origin_period','来源费用名称':'source_component_name'},
}
COMPONENT_LABELS={'现货电能':'spot_energy','合约电能差价':'contract_difference','绿色权益':'green_value','机制差价':'mechanism_difference','偏差收益回收':'deviation_recovery','分摊返还':'allocation','其他费用':'other_fee'}
FEATURE_LABELS={'target_lag_2d':'两日前同期目标值','target_lag_3d':'三日前同期目标值','target_lag_7d':'七日前同期目标值','target_mean_d2':'两日前目标均值','target_min_d2':'两日前目标最小值','target_max_d2':'两日前目标最大值','target_mean_d7':'七日前目标均值','rt_lag_2d_same_slot':'两日前同期实时价','rt_lag_3d_same_slot':'三日前同期实时价','rt_lag_7d_same_slot':'七日前同期实时价','rt_mean_d2':'两日前实时价均值','rt_min_d2':'两日前实时价最小值','rt_max_d2':'两日前实时价最大值','rt_mean_d7':'七日前实时价均值','slot_sin':'时段周期正弦项','slot_cos':'时段周期余弦项','weekday_sin':'星期周期正弦项','weekday_cos':'星期周期余弦项','month_sin':'月份周期正弦项','month_cos':'月份周期余弦项','last_released_reference':'最近已发布参考值','earlier_released_reference':'更早已发布参考值','recent_released_mean':'近期已发布均值'}


# Extend the existing frozen model contracts with readable import headers.
for days in (4,5,6,10,14,21,28):FEATURE_LABELS[f'own_lag_{days}d']=f'本任务{days}日前同期值'
FEATURE_LABELS.update({'own_median_d2_d7':'此前第二至第七日目标中位值','own_mean_d2_d7':'此前第二至第七日目标均值','own_d2_minus_d3':'两日前减三日前同期目标差','own_d2_minus_d7':'两日前减七日前同期目标差','own_d2_relative_peak':'两日前同期目标相对峰值','slot_fraction':'时段在全日的位置比例','doy_sin':'年内周期正弦项','doy_cos':'年内周期余弦项','slot_sin_doy_sin':'时段与年内周期交互一','slot_cos_doy_cos':'时段与年内周期交互二'})
for field,label in {'pv_actual_mw':'光伏实际总出力','load_actual_mw':'直调实际负荷','wind_actual_mw':'风电实际总出力','rt_price':'实时价格','da_price':'日前小时价格'}.items():
    for days in (2,7):FEATURE_LABELS[f'{field}_lag_{days}d']=f'{days}日前同期{label}'
    FEATURE_LABELS[f'{field}_daily_mean_d2']='两日前全天平均'+label
for field,label in {'pv_actual_mw':'光伏出力','load_actual_mw':'直调负荷','wind_actual_mw':'风电出力','rt_price':'实时价','da_price':'日前价','own_target':'本任务目标'}.items():
    for stat,description in {'mean':'均值','last':'末值','min':'最小值','max':'最大值','std':'标准差','change':'末初变化'}.items():FEATURE_LABELS[f'early_d1_{field}_{stat}']='前一日八时前'+label+description


def columns(kind,model=None):
    if kind=='model_input':
        if model is None:raise ValueError('先选择现有模型，模板才可包含其实际输入合同')
        features=model['payload']['policy']['features']
        if any(k not in FEATURE_LABELS for k in features):raise ValueError('该模型有尚未登记业务说明的输入，不能生成不明字段模板')
        return {'时段开始':'start','时段结束':'end',**{FEATURE_LABELS[k]:k for k in features}}
    if kind not in HEADERS:raise ValueError('该资料使用页面表单登记，不含批量时段明细')
    return HEADERS[kind]

def template(kind,model=None):
    stream=io.StringIO();csv.writer(stream).writerow(columns(kind,model));return '\ufeff'+stream.getvalue()

def read(filename,content):
    if not content or len(content)>8388608:raise ValueError('文件须大于零且不超过8MiB')
    suffix=Path(filename).suffix.lower()
    if suffix=='.csv':
        try:rows=list(csv.reader(io.StringIO(content.decode('utf-8-sig'))))
        except UnicodeDecodeError:raise ValueError('CSV请使用UTF-8编码，或上传普通XLSX文件') from None
    elif suffix=='.xlsx':
        from openpyxl import load_workbook
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as z:
                files=z.infolist()
                if len(files)>2000 or sum(f.file_size for f in files)>40*1024**2 or any('vbaproject' in f.filename.lower() or 'externallinks' in f.filename.lower() for f in files):raise ValueError('Excel展开大小、宏或外部连接不符合导入要求')
            book=load_workbook(io.BytesIO(content),read_only=True,data_only=False,keep_links=False)
            if len(book.worksheets)!=1:raise ValueError('导入文件须只含一个数据工作表，避免遗漏其他页')
            sheet=book.worksheets[0];rows=[]
            for n,row in enumerate(sheet.iter_rows()):
                if n>20000:raise ValueError('单批最多20000条明细，请按业务批次拆分')
                values=[]
                for cell in row:
                    if cell.data_type=='f':raise ValueError('不接受Excel公式或缓存计算结果，请提供来源确认的数值')
                    value=cell.value
                    if hasattr(value,'isoformat'):value=value.isoformat()
                    values.append('' if value is None else str(value))
                rows.append(values)
            book.close()
        except (zipfile.BadZipFile,KeyError,OSError):raise ValueError('Excel文件无法解析或不是受支持的普通工作簿') from None
    else:raise ValueError('业务明细支持UTF-8 CSV或普通XLSX；政策PDF/Word请在知识与政策页收录')
    rows=[r for r in rows if any(str(v).strip() for v in r)]
    if len(rows)<2:raise ValueError('文件只有表头或没有明细；模板不会自动填充示例数据')
    if len(rows)>20001:raise ValueError('单批最多20000条明细')
    header=[str(v).strip() for v in rows[0]]
    if len(set(header))!=len(header):raise ValueError('明细表头存在重复列')
    if len(header)>120:raise ValueError('文件列数超过导入上限')
    for i,row in enumerate(rows[1:],2):
        if len(row)!=len(header):raise ValueError(f'第{i}行列数与表头不一致')
    return header,rows[1:]

def parse(kind,filename,content,metadata,model=None):
    expected=columns(kind,model);header,rows=read(filename,content)
    if set(header)!=set(expected):raise ValueError('文件列与当前业务模板不匹配，请重新下载该类型模板；不猜测字段或丢弃未知列')
    parsed=[]
    for n,row in enumerate(rows,2):
        value={expected[h]:str(v).strip() for h,v in zip(header,row)}
        if kind=='model_input':
            features=[]
            for f in model['payload']['policy']['features']:
                raw=value.pop(f)
                try:features.append(None if raw=='' else float(raw))
                except ValueError:raise ValueError(f'第{n}行模型输入包含无法识别的数值') from None
            value['features']=features
        else:
            for k in list(value):
                if value[k]=='':value[k]=None
            if kind=='bill':
                if value['component'] not in COMPONENT_LABELS:raise ValueError(f'第{n}行费用项目不在业务字典中')
                value['component']=COMPONENT_LABELS[value['component']]
            if kind=='bid' and value['segment'] is None:raise ValueError(f'第{n}行报价段缺失，不自动使用默认段')
        parsed.append(value)
    return dict(metadata,rows=parsed,**({'feature_names':model['payload']['policy']['features']} if kind=='model_input' else {}))

def preview(store,kind,payload,profile_id,source_kind,access,parent_id=None):
    from pydantic import ValidationError
    try:
        p,refs=ledger.validate_payload(store,kind,payload,profile_id,source_kind,access,parent_id)
    except ValidationError as e:
        # Do not echo submitted bodies, identifiers, file data or validation input values.
        messages=[]
        for err in e.errors(include_input=False)[:20]:
            loc=err['loc'];row=next((x for x in loc if isinstance(x,int)),None)
            messages.append(('明细第'+str(row+1)+'行：' if row is not None else '业务字段：')+'必填项、日期、单位或数值范围不符合模板')
        return dict(valid=False,errors=list(dict.fromkeys(messages)),row_count=len(payload.get('rows',[])),rows=[])
    except (ValueError,PermissionError) as e:
        if isinstance(e,PermissionError):raise
        return dict(valid=False,errors=[str(e)],row_count=len(payload.get('rows',[])),rows=[])
    rows=p.get('rows',[])
    return dict(valid=True,errors=[],row_count=len(rows),rows=rows[:20],notice='预览已按真实字段、时段、引用和用途校验；尚未写入业务记录，预览通过不表示来源真实性或正式业务资格已核验。')
