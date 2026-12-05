"""Read-only design preview over the already-authorized public data source.

This does not import the application, execute models, or write business records.
"""
import argparse
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--port',type=int,default=18567)
    args=parser.parse_args();root=args.root.resolve()
    index=Path(__file__).with_name('index.html')
    chart=root/'runtime/acceptance/side-ui-bf2b5a49e329/apps/web/node_modules/echarts/dist/echarts.min.js'
    database=root/'runtime/data/energy.sqlite3'

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed=urlparse(self.path)
            try:
                if parsed.path in ('/','/index.html'):
                    return self.send_file(index,'text/html; charset=utf-8')
                if parsed.path=='/vendor/echarts.min.js':
                    return self.send_file(chart,'text/javascript; charset=utf-8')
                if parsed.path!='/data':return self.answer(404,{'error':'该预览没有此页面'})
                query=parse_qs(parsed.query)
                if set(query)!={'start','end'}:raise ValueError('请选择开始和结束日期')
                start=date.fromisoformat(query['start'][0]);end=date.fromisoformat(query['end'][0])
                if not 0<=(end-start).days<31:raise ValueError('请查看1至31天的范围；可切换月份查看更早的历史。')
                with sqlite3.connect('file:'+str(database)+'?mode=ro',uri=True) as connection:
                    connection.row_factory=sqlite3.Row
                    source=connection.execute('SELECT id FROM energy_source WHERE content_hash=? ORDER BY rowid LIMIT 1',('a530a363c9870051a08d11d3f5baad6f0927a48a3f4bcbcb35af9f8b3d02ee58',)).fetchone()
                    if not source:raise ValueError('没有已登记的CAISO来源资料')
                    sid=source['id'];bounds=connection.execute('SELECT min(start_at),max(start_at) FROM energy_interval WHERE source_id=?',(sid,)).fetchone()
                    rows=connection.execute('SELECT start_at,end_at,values_json FROM energy_interval WHERE source_id=? AND substr(start_at,1,10)>=? AND substr(start_at,1,10)<=? ORDER BY start_at',(sid,start.isoformat(),end.isoformat())).fetchall()
                beijing=datetime.now(ZoneInfo('Asia/Shanghai'))
                fixed_day=date.fromisoformat(bounds[1][:10]);observed=datetime.fromisoformat(fixed_day.isoformat()+'T00:00:00+00:00')+timedelta(hours=beijing.hour)
                forecasts={'solar_da_forecast_mw','wind_da_forecast_mw','load_da_forecast_mw'}
                output=[]
                for row in rows:
                    values=json.loads(row['values_json']);hidden=[]
                    # Respect the current demo disclosure boundary for its last
                    # source day. Earlier history is already closed and visible.
                    if row['start_at'][:10]==fixed_day.isoformat() and datetime.fromisoformat(row['end_at'])>observed:
                        for field in values:
                            if field not in forecasts and not field.startswith('dam_lmp') and isinstance(values[field],(int,float)):
                                values[field]=None;hidden.append(field)
                    output.append({'start':row['start_at'],'end':row['end_at'],'values':values,'hidden':hidden})
                return self.answer(200,{'rows':output,'available_start':bounds[0][:10],'available_end':bounds[1][:10]})
            except (ValueError,KeyError):return self.answer(422,{'error':'日期范围无效，请选择连续1至31天。'})
            except Exception:return self.answer(503,{'error':'暂时无法读取资料，已有业务数据未修改。'})

        def do_POST(self):self.answer(405,{'error':'设计预览只读，不接受业务写入'})
        def answer(self,status,data):
            body=json.dumps(data,ensure_ascii=False,allow_nan=False).encode()
            self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        def send_file(self,path,kind):
            body=path.read_bytes();self.send_response(200);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        def log_message(self,*args):pass

    ThreadingHTTPServer(('0.0.0.0',args.port),Handler).serve_forever()


if __name__=='__main__':main()
