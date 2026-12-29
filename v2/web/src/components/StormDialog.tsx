import { useEffect, useRef, useState } from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { findAndReplace } from 'mdast-util-find-and-replace'
import type { Root, Link } from 'mdast'
import { ArrowUpRight, BookOpen, Download, X } from 'lucide-react'
import { post, snapshot, TIMEOUT, type Analysis, type Dossier } from '../api'
import { download } from './CitationReader'

function citationLinks(count:number) {
  return (tree:Root)=>{
    findAndReplace(tree,[/\[\s*(\d+(?:\s*,\s*\d+)*)\s*\]/g,(_,group:string)=>
      group.split(',').map(Number).filter(i=>i>=1 && i<=count).map((i):Link=>({
        type:'link',url:`#ref-${i}`,children:[{type:'text',value:`⁽${i}⁾`}]
      }))],{ignore:['link','linkReference']})
  }
}

export default function StormDialog({data,offline}:{data:Analysis;offline:boolean}) {
  const [report,setReport] = useState<Dossier>()
  const active = useRef<AbortController|null>(null)
  useEffect(()=>()=>active.current?.abort(),[])
  const [busy,setBusy] = useState(false)
  const [saved,setSaved] = useState(false)
  async function load() {
    if (report || busy) return
    setBusy(true)
    const request = new AbortController()
    active.current=request
    try {
      if (offline) throw Error()
      const book=await post<Dossier>('storm',{topic:data.article.title,id:data.id,sources:data.sources},TIMEOUT.report,request.signal)
      if(!request.signal.aborted) setReport(book)
    } catch {
      if(request.signal.aborted) return
      try {
        const {storm} = await snapshot()
        if(request.signal.aborted) return
        const book = typeof storm.markdown==='string' ? storm as Dossier :
          (storm as Record<string,Dossier>)[data.id] || (storm as Record<string,Dossier>)[data.input]
        if (!book || !(book.topic===data.article.title || book.sources.some(r=>data.sources.some(s=>s.url===r.url)))) throw Error()
        setReport(book)
        setSaved(true)
      } catch {
        if(request.signal.aborted) return
        const markdown=data.sources.map((s,i)=>`## ${s.title} [${i+1}]\n\n${s.text.slice(0,420)} [${i+1}]`).join('\n\n')
        setReport({topic:data.article.title,markdown,sources:data.sources,personas:[],mode:'extractive'})
        setSaved(true)
      }
    } finally {if(!request.signal.aborted)setBusy(false)}
  }
  const label=report?.mode==='extractive'?'출처별 원문 발췌':report?.mode==='multi_perspective_gemini'?'Gemini 세 관점 분석':report?.mode==='storm'?'STORM 심층 보고서':'심층 보고서'
  return <Dialog.Root onOpenChange={v=>{if(v)void load();else {active.current?.abort();setBusy(false)}}}>
    <Dialog.Trigger className="storm"><BookOpen/> STORM 심층 보고서 <ArrowUpRight/></Dialog.Trigger>
    <Dialog.Portal>
      <Dialog.Overlay className="shade"/>
      <Dialog.Content className="publication" aria-describedby={undefined}>
        <Dialog.Close className="close" aria-label="보고서 닫기"><X/></Dialog.Close>
        <small>{label} {saved?' / 저장 자료':''}</small>
        <Dialog.Title>{report?.topic || data.article.title}</Dialog.Title>
        {busy && <p role="status">출처를 대조하고 있습니다. 분석이 어려우면 자료별 발췌를 제공합니다.</p>}
        {report?.mode==='extractive' && <p>심층 분석 대신 출처의 문장을 그대로 모았습니다. AI 판정이나 인터뷰 결과가 아닙니다.</p>}
        {report && <>
          <div className="personas">{report.personas.map(p=><p key={p}>{p}</p>)}</div>
          <Markdown remarkPlugins={[remarkGfm,[citationLinks,report.sources.length]]} components={{img:()=>null}}>
            {report.markdown}
          </Markdown>
          <h3>각주</h3>
          {report.sources.map((s,i)=><p key={s.url} id={`ref-${i+1}`}><a href={s.url} target="_blank" rel="noreferrer">[{i+1}] {s.title} ↗</a></p>)}
          <button onClick={()=>download(report.topic,report.markdown,report.sources)}><Download/> .md 저장</button>
        </>}
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>
}
