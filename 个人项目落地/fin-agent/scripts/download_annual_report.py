# -*- coding: utf-8 -*-
"""
上市公司年报下载工具（巨潮资讯网 cninfo）
用法: python download_annual_report.py <stock_code> <name> [year]
示例: python download_annual_report.py 600519 贵州茅台 2023
"""
import io,sys,json,urllib.request,urllib.parse,os
sys.stdout=io.TextIOWrapper(sys.stdout.buffer,encoding='utf-8')

# 常见公司 cninfo orgId 查找表（SSE=gssh0..., SZSE=gssz0...）
ORG_IDS={
 '600519':('gssh0600519','sse','贵州茅台'),
}
H={'User-Agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36',
   'Referer':'http://www.cninfo.com.cn/new/commonUrl/pageOfSearch?url=disclosure/list/search',
   'X-Requested-With':'XMLHttpRequest'}

def query_annuals(code,orgId,plate,year):
    se=f'{year}-01-01~{int(year)+1}-12-31'
    body=urllib.parse.urlencode({'stock':f'{code},{orgId}','tabName':'fulltext','pageSize':'30','pageNum':'1','column':plate,'category':'category_ndbg_szsh','plate':plate,'seDate':se}).encode()
    req=urllib.request.Request('http://www.cninfo.com.cn/new/hisAnnouncement/query',data=body,headers=H)
    with urllib.request.urlopen(req,timeout=20) as r:
        return json.loads(r.read().decode('utf-8','ignore')).get('announcements') or []

def download(url,path):
    req=urllib.request.Request(url,headers={'User-Agent':H['User-Agent']})
    with urllib.request.urlopen(req,timeout=60) as r, open(path,'wb') as f:
        data=r.read(); f.write(data); return len(data)

def main():
    if len(sys.argv)<3:
        print(__doc__); 
        code,name=sys.argv[1],sys.argv[2] if len(sys.argv)>2 else ''
        sys.exit(1)
    code=sys.argv[1]; name=sys.argv[2]; year=sys.argv[3] if len(sys.argv)>3 else '2023'
    info=ORG_IDS.get(code)
    if not info:
        print(f'暂无 {code} 的 orgId，请补充 ORG_IDS 或手动传入'); sys.exit(1)
    orgId,plate,cn=info
    name=name or cn
    print(f'查询 {name}({code}) {year} 年度报告...')
    anns=query_annuals(code,orgId,plate,year)
    # 选中文版、标题含"年度报告"且不含"摘要/英文/已取消/更正"
    target=None
    for a in anns:
        t=a.get('announcementTitle','')
        if f'{year}年年度报告' in t and '摘要' not in t and '英文' not in t and '更正' not in t and '已取消' not in t:
            target=a; break
    if not target:
        print('未找到符合条件的年报，候选：')
        for a in anns[:8]: print('  -',a.get('announcementTitle'))
        sys.exit(1)
    url='http://static.cninfo.com.cn/'+target['adjunctUrl']
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    outdir = os.path.join(project_root, 'data', 'raw', '年报')
    os.makedirs(outdir,exist_ok=True)
    fname=f'{name}_{year}年年度报告.pdf'
    path=os.path.join(outdir,fname)
    print(f'下载: {url}')
    size=download(url,path)
    print(f'完成: {path} ({size/1024/1024:.1f} MB)')

if __name__=='__main__': main()
