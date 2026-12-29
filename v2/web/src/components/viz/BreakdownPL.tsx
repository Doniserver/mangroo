import { Fragment, useState } from 'react'
import type { Viz } from '../../api'
import Chart from './Chart'

export default function BreakdownPL({data}:{data:Viz['breakdown_pl']}) {
  const [open,setOpen] = useState(0)
  const {waterfall,tree} = data
  const industry = tree[0]?.category==='업황 부진 업종'
  const baseline = waterfall.reduce((state,r)=>{
    const sum=r.kind==='total'?r.delta:state.sum+r.delta
    return {sum,values:[...state.values,r.kind==='total'?0:Math.min(sum,state.sum)]}
  },{sum:0,values:[] as number[]}).values
  return <>
    <div className="chart-lead"><h3>{industry?'부진 업종 증감':'최근 두 기록일의 자료 증감'}</h3><span>{industry?'원문 [1] / 업종 수':'발표·수정일 / 자료 수'}</span></div>
    <div className="bridge">
      <table>
        <thead><tr>{['구분','이전','현재','차이'].map(x=><th key={x}>{x}</th>)}</tr></thead>
        <tbody>{tree.map((t,i)=><Fragment key={t.category}>
          <tr><td><button aria-expanded={open===i} onClick={()=>setOpen(i===open?-1:i)}>{i===open?'−':'+'} {t.category}</button></td>
            <td>{t.prev_label}</td><td>{t.curr_label}</td><td>{t.delta_note}</td></tr>
          {i===open && t.children.map((c,j)=><tr className="detail" key={j}><td>{c.name}</td><td colSpan={3}>{c.status} / {c.note}</td></tr>)}
        </Fragment>)}</tbody>
      </table>
      {waterfall.length>0?<Chart label="단계별 증감과 누적 합계" height={310} draw={(p,w)=>({
        grid:{left:36,right:12,top:36,bottom:w<480?82:56},
        xAxis:{type:'category',data:waterfall.map(x=>x.name),axisTick:{show:false},axisLabel:{interval:0,rotate:w<480?35:0,color:p.sub}},
        yAxis:{type:'value',minInterval:1,splitLine:{lineStyle:{color:p.rule}},axisLabel:{color:p.sub}},
        series:[
          {type:'bar',stack:'delta',silent:true,itemStyle:{color:'transparent'},data:baseline},
          {type:'bar',stack:'delta',barMaxWidth:72,data:waterfall.map(r=>({
            value:Math.abs(r.delta),itemStyle:{color:r.kind==='total'?p.blue:r.delta>0?p.signal:p.green},
            label:{show:true,position:'top',formatter:(r.kind==='delta'&&r.delta>0?'+':'')+r.delta,color:p.ink,fontSize:16,fontWeight:700},
            tooltip:{formatter:()=>`${r.name} ${r.delta}`}}))}
        ]})}/>:<p>다른 날짜의 자료가 있어야 증감을 비교할 수 있습니다.</p>}
    </div>
  </>
}
