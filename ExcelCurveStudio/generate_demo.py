from datetime import datetime, timedelta
from pathlib import Path
import json
from openpyxl import Workbook

def main():
    book=Workbook(); sheet=book.active; sheet.title='车辆信号'
    sheet.append(['车辆VIN码','采集时间','上报时间','鼓风机PWM','压缩机状态','蒸发器温度','空调模式','车外温度','整车车速'])
    base=datetime(2026,12,1,10)
    for car in range(2):
        for i in [0,1,2,4,5,6]:
            t=base+timedelta(seconds=i*10)
            temps=[round(12+car*2-i*.6-j*.12,2) for j in range(10)]
            if i==2: temps[3]=None
            states=['ON']*10 if i%2==0 else ['ON']*2+['OFF']*8
            sheet.append([f'DEMO-VIN-0000000{car+1}',str(t),str(t+timedelta(seconds=13)),','.join(str(float(v)) for v in range(30+car*5+i*2,40+car*5+i*2)),','.join(states),json.dumps([','.join('null' if v is None else str(v) for v in temps)]),{2:'DEFROST',5:'VENT'}.get(i,'AUTO'),18+car,str(list(range(i*3,i*3+10)))])
    sheet.freeze_panes='D2'
    book.save(Path(__file__).with_name('demo.xlsx'))

if __name__=='__main__': main()
