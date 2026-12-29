import { useEffect, useRef, useState } from 'react'
import { toast, Toaster } from 'sonner'
import { analyze, snapshot, TIMEOUT, type Analysis, type Progress, type Recent } from './api'
import SearchHeader from './components/SearchHeader'
import SourcesStrip from './components/SourcesStrip'
import CitationReader, { ArticleHeader } from './components/CitationReader'
import GlobalWarningBanner from './components/viz/GlobalWarningBanner'
import VizStage from './components/viz/VizStage'
import SourceAuditBoard from './components/viz/SourceAuditBoard'
import FactTimelinePanel from './components/FactTimelinePanel'
import WikiRabbitHole from './components/WikiRabbitHole'
import StormDialog from './components/StormDialog'

export default function App() {
  const [progress,setProgress] = useState<Progress>({})
  const [result,setResult] = useState<Analysis>()
  const [history,setHistory] = useState<Recent[]>([])
  const [error,setError] = useState('')
  const [trail,setTrail] = useState<Recent[]>([])
  const [selected,highlight] = useState<number[]>([])
  const active = useRef<AbortController | null>(null)
  const last = useRef<{data:Analysis;path:Recent[];offline:boolean}|null>(null)
  useEffect(() => {
    const abort = new AbortController()
    fetch('/api/v2/history',{signal:AbortSignal.any([abort.signal,AbortSignal.timeout(TIMEOUT.network)])})
      .then(r => r.json()).then(rows => {
        if (!abort.signal.aborted && Array.isArray(rows) && !active.current) setHistory(rows)
      }).catch(() => {})
    return () => abort.abort()
  },[])

  async function search(input:string, path:Recent[] = []) {
    active.current?.abort()
    highlight([])
    setError('')
    setResult(undefined)
    setTrail(path)
    window.scrollTo(0,0)
    if (!input) {
      last.current=null
      return setProgress({})
    }
    const controller = new AbortController()
    active.current = controller
    const signal = AbortSignal.any([controller.signal,AbortSignal.timeout(TIMEOUT.analysis)])
    setProgress({input,stage:'원문 읽기'})
    try {
      let data:Analysis
      let offline = false
      try {
        data = await analyze(input, signal, part => {
          if (!signal.aborted) setProgress(prev => ({...prev,...part}))
        })
      } catch (e) {
        if (controller.signal.aborted || e instanceof RangeError) throw e
        const found = (await snapshot()).analyses.find(a => a.input === input || a.article.url === input)
        if (!found) throw Error()
        data = found
        offline = true
      }
      if (controller.signal.aborted) return
      last.current={data,path,offline}
      setResult(data)
      setProgress({...data,offline})
      setHistory(old => [{id:data.id,title:data.article.title,input},...old.filter(a=>a.input!==input)].slice(0,30))
    } catch (e) {
      if (controller.signal.aborted) return
      if(last.current) {
        setResult(last.current.data)
        setProgress({...last.current.data,offline:last.current.offline})
        setTrail(last.current.path)
      } else setProgress({})
      const reason = e instanceof RangeError ? e.message : '서버와 연결되지 않고 일치하는 저장본도 없습니다. 잠시 후 다시 시도해 주세요.'
      setError(reason)
      toast.error(reason)
    }
  }

  return <>
    <SearchHeader input={progress.input} search={search} history={history} error={error}/>
    {progress.input && <main className="page">
      {result && <ArticleHeader data={result}/>}
      <SourcesStrip progress={progress}/>
      {result ? <>
      <GlobalWarningBanner data={result}/>
      {result.viz && <VizStage viz={result.viz} sources={result.sources} explore={q=>search(q,[...trail,{input:result.input,id:result.id,title:result.article.title}])}/>}
      <div className="columns">
        <div>
          <CitationReader data={result}/>
          <FactTimelinePanel data={result} selected={selected}/>
          <StormDialog data={result} offline={!!progress.offline}/>
        </div>
        <div>
          {result.viz && <SourceAuditBoard audit={result.viz.source_audit} highlight={highlight}/>}
          <WikiRabbitHole data={result} trail={trail} search={search}/>
        </div>
      </div></> : <div className="columns waiting" aria-busy="true">
        <div><h1>{progress.article?.title || progress.input.slice(0,100)}</h1>
          {progress.summary?.easy.map(item => <p key={item}>{item}</p>)}
          <i/><i/><i/></div><div><h2>주장과 근거를 살펴보고 있습니다</h2><i/><i/><i/></div>
      </div>}
    </main>}
    <Toaster position="bottom-center" richColors/>
  </>
}
