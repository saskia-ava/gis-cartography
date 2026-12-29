"""Read local Excel/CSV tables, preserving text keys. No macros or formula execution."""
from pathlib import Path
import numpy as np
import pandas as pd
from sources import sha

ALIASES={
    'x':('经度','lon','lng','longitude','long','x','x坐标','东坐标','easting'),
    'y':('纬度','lat','latitude','y','y坐标','北坐标','northing'),
    'key':('code','adcode','id','geoid','区划代码','行政区划代码','行政代码','区域代码','地區號碼','编码','区码','编号','像元值','栅格值','分类码','区县代码'),
    'label':('名称','站点名称','站点','站名','监测站','name','label','station','地名','点位'),
    'value':('value','数值','值','得分','score','指标值','监测值','观测值','浓度','指标')
}
def field(df,role,given=None):
    if given:
        if given not in df: raise ValueError(f'找不到列 {given}。可用列 {list(df)}')
        return given
    found=[s for s in df if s.casefold() in ALIASES[role]]
    if len(found)>1: raise ValueError(f'{role} 候选列有多列 {found}，请显式指定')
    return found[0] if found else None

def numeric(df,k):
    v=pd.to_numeric(df[k],errors='coerce').astype(float)
    bad=~np.isfinite(v)
    if bad.any():
        raise ValueError(f'{k} 有空值、非数字或公式未缓存，数据行 {list(np.flatnonzero(bad)[:10]+1)}')
    return v

def table(a,report):
    src=Path(a.excel or a.csv).expanduser()
    if not src.is_file(): raise ValueError(f'找不到表格 {src}')
    ext=src.suffix.lower()
    sheet=a.sheet
    kw=dict(header=None,dtype=str,keep_default_na=False)
    if ext in ('.xlsx','.xlsm','.xls'):
        with pd.ExcelFile(src,engine='xlrd' if ext=='.xls' else 'openpyxl') as book:
            if not sheet and len(book.sheet_names)!=1:
                raise ValueError(f'多个工作表，请用 --sheet 选择 {book.sheet_names}')
            sheet=sheet or book.sheet_names[0]
            if sheet not in book.sheet_names: raise ValueError(f'可用工作表 {book.sheet_names}')
            df=pd.read_excel(book,sheet_name=sheet,**kw)
    elif ext=='.csv':
        if sheet: raise ValueError('CSV 没有工作表')
        df=pd.read_csv(src,encoding='utf-8-sig',**kw)
    else: raise ValueError('支持 .xlsx、.xlsm、.xls 和 UTF-8 CSV')
    if not 1<=a.header<len(df): raise ValueError('检查 --header 行号与数据行')
    df=df.iloc[a.header-1:].fillna('').apply(lambda s:s.str.strip())
    df=df.loc[:,(df!='').any(axis=0)]
    cols=df.iloc[0].tolist()
    if not all(cols) or len(cols)!=len(set(cols)): raise ValueError('有空白或重复表头，请检查 --header')
    df=df.iloc[1:].copy()
    df.columns=cols
    df=df.loc[(df!='').any(axis=1)].reset_index(drop=True)
    if df.empty: raise ValueError('工作表无有效数据')
    report['table']=dict(file=src.name,sha256=sha(src),sheet=sheet,header=a.header,rows=len(df))
    from content import filter_table
    return filter_table(a,df,report['table'])

def choose_value(a,df,exclude,required=True):
    exclude=exclude|{a.year_column,a.point_zone}
    k=field(df,'value',a.value)
    if k in exclude and k is not None: raise ValueError('指标列不能与坐标、代码或标签重复')
    if not k:
        possible=[s for s in df if s not in exclude and s.casefold() not in ALIASES['key'] and s.casefold() not in ('year','年份','年度','年','统计年份') and pd.to_numeric(df[s],errors='coerce').notna().all()]
        if len(possible)==1: k=possible[0]
        elif required or len(possible)>1: raise ValueError(f'请用 --value 指定指标，候选 {possible}')
    return k

def join(a,df,keys,report):
    k=field(df,'key',a.csv_id)
    if not k: raise ValueError(f'请用 --table-id 指定关联列 {list(df)}')
    value=choose_value(a,df,{k})
    if df[k].eq('').any() or df[k].duplicated().any(): raise ValueError(f'{k} 存在空值或重复代码')
    s=numeric(df,value)
    s.index=df[k]
    want=set(keys)
    missing=sorted(want-set(s.index))
    extra=sorted(set(s.index)-want)
    if missing or extra:
        raise ValueError(f'代码不一致，表中缺 {missing[:10]}，多 {extra[:10]}。核对文本前导零及年份')
    a.value=value
    report['thematic']={**report['table'],'key':k,'field':value,'legend':a.legend or value}
    return s

def workbook(path,frames):
    """Write plain cell values; never interpret external labels as Excel formulas."""
    from openpyxl import Workbook
    from openpyxl.styles import PatternFill,Font,Alignment
    from openpyxl.utils import get_column_letter
    wb=Workbook()
    wb.remove(wb.active)
    for title,df in frames.items():
        ws=wb.create_sheet(title)
        ws.freeze_panes='B2'
        ws.sheet_view.showGridLines=False
        ws.sheet_properties.pageSetUpPr.fitToPage=True
        ws.page_setup.fitToWidth=1
        ws.page_setup.fitToHeight=0
        ws.page_setup.orientation='landscape'
        ws.row_dimensions[1].height=26
        for j,header in enumerate(df.columns,1):
            col=get_column_letter(j)
            ws.column_dimensions[col].width=min(44,max(16,2*len(header)+3,
                max((len(str(x))*1.7+3 for x in df[header].head(80)),default=0)))
            cell=ws.cell(1,j,header)
            cell.data_type='s'
            cell.fill=PatternFill('solid',fgColor='134D55')
            cell.font=Font(name='Calibri',color='FFFFFF',bold=True)
            cell.alignment=Alignment(vertical='center')
        for i,row in enumerate(df.itertuples(index=False,name=None),2):
            for j,v in enumerate(row,1):
                c=ws.cell(i,j,None if pd.isna(v) else v)
                if isinstance(v,str): c.data_type='s'
                if isinstance(v,float): c.number_format='#,##0.0000'
                if i%2==0: c.fill=PatternFill('solid',fgColor='E8F4F1')
        ws.auto_filter.ref=ws.dimensions
    wb.save(path)

