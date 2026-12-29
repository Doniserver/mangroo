import { useState } from 'react'
import type { Analysis, Viz } from '../../api'
import Chart from './Chart'

export default function KeywordMBA({basket,sources,explore}:{basket:Viz['keyword_basket'];sources:Analysis['sources'];explore:(q:string)=>void}) {
  const [base,setBase]=useState(0)
  const [sub,setSub]=useState(-1)
  const group=basket[base]
  if(!group) return <p>공동 언급을 계산할 기사 문장이 없습니다.</p>
  const related=group.related_sub
  const current=related[sub]
  const other=basket.find(x=>x.keyword===current?.term)
  const entry=current ? other ?? {keyword:current.term,wiki_summary:'',wiki_url:'',questions:[
    {role:'회의',q:`${current.term} 관련 근거가 ${group.keyword} 전망을 뒷받침하나요?`},
    {role:'산업',q:`${current.term} 변화로 ${group.keyword} 산업은 어떤 영향을 받나요?`},
    {role:'소비',q:`${current.term} 변화가 소비자 가격이나 선택에 미칠 영향은?`},
  ]} : group
  return <>
    <div className="chart-lead"><h3>함께 등장하는 말</h3><span>기사 문장 기준 / 동시 언급 비율순</span></div>
    <div className="pivots">{basket.map((item,i)=><button key={item.keyword} aria-pressed={base===i} onClick={()=>{setBase(i);setSub(-1)}}>{item.keyword}</button>)}</div>
    <div className="bridge">
      <div>
        {related.length?<Chart label="관련어별 동시 언급 비율과 향상도" height={Math.max(224,related.length*38+48)} select={i=>setSub(i)}
          draw={(p,w)=>({
            grid:{top:8,bottom:32,left:Math.min(92,w*.24),right:94},
            xAxis:{type:'value',splitNumber:3,axisLabel:{formatter:'{value}%',color:p.sub},splitLine:{lineStyle:{color:p.rule}}},
            yAxis:{type:'category',inverse:true,data:related.map(t=>t.term),axisLabel:{interval:0,color:p.ink,width:Math.min(84,w*.22),overflow:'truncate'},axisTick:{show:false}},
            series:[{type:'bar',barWidth:16,data:related.map((r,i)=>({value:+(r.support*100).toFixed(2),
              itemStyle:{color:i===sub?p.signal:p.blue},label:{show:true,position:'right',color:p.ink,
                formatter:`${(r.support*100).toFixed(1)}%  ${r.lift.toFixed(2)}×`}}))}]
          })}/>:<p>관련어가 함께 등장한 문장이 없습니다.</p>}
        <div className="chart-links">{related.map((r,i)=><button key={r.term} onClick={()=>setSub(i)} aria-pressed={sub===i}>{r.term}</button>)}</div>
        <small>배수는 두 단어가 독립적일 때의 예상 비율에 비해 실제로 함께 나온 비율입니다.</small>
      </div>
      <div className="concept">
        <h3>{entry.keyword}</h3>
        {entry.wiki_url && <p>{entry.wiki_summary.slice(0,230)} <a href={entry.wiki_url} target="_blank" rel="noreferrer">위키백과 ↗</a></p>}
        {current && <>
          <b>{group.keyword} × {current.term}</b>
          <p>{current.blurb}</p>
          <button className="question" onClick={()=>explore(current.term)}>{current.term} 더 알아보기 →</button>
          <div className="chart-links">{sources.map((s,i)=>s.url && (s.url===current.url || (s.text.includes(current.term) && s.text.includes(group.keyword)))?
            <a key={s.url} href={s.url} target="_blank" rel="noreferrer">[{i+1}] {s.domain} ↗</a>:null)}</div>
        </>}
        {entry.questions.map(({role,q})=><button key={role} className="question" onClick={()=>explore(q)}><span>{role}</span>{q}</button>)}
      </div>
    </div>
  </>
}
