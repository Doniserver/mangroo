import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowUpRight, Bookmark, Check, Link2, Plus, RefreshCw } from 'lucide-react'
import { toast } from 'sonner'
import { post, TIMEOUT, type Analysis } from '../api'
import './Library.css'

export type Saved = {id:string; sample:boolean; title:string; published_at:string}
type Dispatch = {article_id:string; title:string; url:string; url_key:string; published_at:string; outlet:string; reason:string}
type Folder = {id:number; name:string; daily:boolean; last_run:string|null; checked:string[]; failed:string[]; articles:Saved[]; news:Dispatch[]}
type Library = {folders:Folder[]; archive:{channel:string; count:number; start:string; end:string}[]}
type Desk = ReturnType<typeof useLibrary>
const labels:Record<string,string> = {cross:'비교 기사',dart:'전자공시',hn:'해커뉴스'}
const refreshTimeout = 30000

export function useLibrary() {
  const [library,setLibrary] = useState<Library>()
  const [busy,setBusy] = useState('')
  const [error,setError] = useState('')
  const current = useRef<AbortController|null>(null)
  const load = useCallback(async () => {
    current.current?.abort()
    const controller = new AbortController()
    current.current = controller
    try {
      const response = await fetch('/api/v2/library',{cache:'no-store',signal:AbortSignal.any([controller.signal,AbortSignal.timeout(TIMEOUT.network)])})
      if (!response.ok) throw Error()
      const value:Library = await response.json()
      if (!controller.signal.aborted) { setLibrary(value); setError('') }
    } catch {
      if (!controller.signal.aborted) setError('폴더를 열지 못했습니다. 첫 면에서 저장된 예시를 읽을 수 있습니다.')
    }
  },[])
  useEffect(() => {
    void load()
    return () => current.current?.abort()
  },[load])

  async function change(path:string,body:unknown) {
    if (busy) return
    current.current?.abort()
    setBusy(path)
    setError('')
    try {
      const value = await post<Library>('library/'+path,body,path.endsWith('refresh') ? refreshTimeout : TIMEOUT.network)
      setLibrary(value)
      return value
    } catch (reason) {
      await load()
      const message = reason instanceof Error && /[가-힣]/.test(reason.message)
        ? reason.message : '처리 결과를 확인하지 못했습니다. 폴더 상태를 다시 확인해 주세요.'
      setError(message)
      toast.error(message)
    } finally { setBusy('') }
  }
  return {library, busy, error, load, change}
}

export function Archive({desk}:{desk:Desk}) {
  const rows = desk.library?.archive
  if (!rows?.length) return null
  return <details className="archive-strip">
    <summary>비교 자료실 <b>{rows.reduce((n,r)=>n+r.count,0)}건</b></summary>
    {rows.map(r=><p key={r.channel}>{labels[r.channel]||r.channel} {r.count}건 <time>{r.start.slice(0,10)} ~ {r.end.slice(0,10)}</time></p>)}
    <small>전체 보관량입니다. 각 기사에서 실제로 대조한 출처 수와 다릅니다.</small>
  </details>
}

function Create({desk,done}:{desk:Desk; done?:(folder:Folder)=>void}) {
  const [name,setName] = useState('')
  return <form className="new-folder" onSubmit={async e=>{
    e.preventDefault()
    const value = name.trim()
    if (!value) return
    const found = (await desk.change('folders',{name:value}))?.folders.find(f=>f.name===value)
    if (found) { setName(''); done?.(found) }
  }}>
    <input aria-label="새 폴더 이름" placeholder="새 폴더 이름" maxLength={40} value={name} onChange={e=>setName(e.target.value)}/>
    <button disabled={!name.trim()||!!desk.busy}><Plus/>만들기</button>
  </form>
}

export function SaveArticle({desk,data,sample}:{desk:Desk;data:Analysis;sample:boolean}) {
  const folders = desk.library?.folders || []
  const saved = (folder:Folder) => folder.articles.some(a=>a.id===data.id)
  async function toggle(folder:Folder) {
    const add = !saved(folder)
    if (await desk.change(`${folder.id}/save`,{article_id:data.id,sample,saved:add}))
      toast.success(`${folder.name}에서 ${add?'이 기사를 볼 수 있습니다.':'기사를 뺐습니다.'}`)
  }
  async function copy() {
    const url = new URL('/',location.href)
    url.searchParams.set(sample?'sample':'read',data.id)
    try {
      await navigator.clipboard.writeText(url.href)
      toast.success('이 기기에서 열 수 있는 분석 링크를 복사했습니다.')
    } catch { toast.error('링크를 복사하지 못했습니다.') }
  }
  return <div className="save-article">
    <details>
      <summary><Bookmark/>{folders.some(saved)?'저장됨':'저장'}</summary>
      <div>
        {!desk.library ? <button onClick={desk.load}>폴더 다시 연결</button> : <>
          {folders.map(f=><button key={f.id} disabled={!!desk.busy} aria-pressed={saved(f)} onClick={()=>toggle(f)}>
            {saved(f)?<Check/>:<Plus/>}{f.name}</button>)}
          <Create desk={desk} done={folder=>{if (!saved(folder)) void toggle(folder)}}/>
          <small>새 폴더를 만들면 이 기사도 담습니다.</small>
        </>}
      </div>
    </details>
    <button onClick={copy} aria-label="분석 링크 복사"><Link2/>복사</button>
  </div>
}

function UpdateControls({desk,folder:f}:{desk:Desk;folder:Folder}) {
  return <div className="update-controls">
    <label><input type="checkbox" checked={f.daily} disabled={!!desk.busy} onChange={e=>desk.change(`${f.id}/daily`,{enabled:e.target.checked})}/> 매일 오전 7시</label>
    <button disabled={!f.articles.length||!!desk.busy} onClick={()=>desk.change(`${f.id}/refresh`,{})}>
      <RefreshCw/>{desk.busy===`${f.id}/refresh`?'확인 중…':'지금 확인'}</button>
  </div>
}

export function LibraryPage({desk,news,read,home,analyze}:{desk:Desk;news:boolean;read:(article:Saved)=>void;home:()=>void;analyze:(url:string)=>void}) {
  const [filter,setFilter] = useState(0)
  const folders = desk.library?.folders || []
  const selected = folders.filter(f=>!filter||filter===f.id)
  const entries = selected.flatMap(f=>f.news.map(item=>({item,folder:f,source:f.articles.find(a=>a.id===item.article_id)})))
    .sort((a,b)=>b.item.published_at.localeCompare(a.item.published_at))
    .filter(({item},i,all)=>all.findIndex(r=>r.item.url_key===item.url_key)===i)
  return <main className="home-page library">
    <h1>{news?'그래서 어떻게 됐어?':'폴더함'}</h1>
    <p>{news?'담은 기사보다 나중에 나온 제목과 공시를 비교합니다. 새 사실인지는 원문에서 확인하세요.':'같은 주제의 기사를 모으고, 뒷소식을 받을 폴더를 고르세요.'}</p>
    {desk.error && <p role="alert">{desk.error} <button onClick={desk.load}>다시 연결</button></p>}
    {!desk.library ? !desk.error && <p role="status">폴더를 여는 중입니다.</p> : <>
      {!news && <Create desk={desk} done={f=>setFilter(f.id)}/>}
      {folders.length>1 && <div className="folder-filter">
        <button aria-pressed={!filter} onClick={()=>setFilter(0)}>전체</button>
        {folders.map(f=><button key={f.id} aria-pressed={filter===f.id} onClick={()=>setFilter(f.id)}>{f.name}</button>)}
      </div>}
      {!folders.length && <p>기사 화면에서 ‘저장’을 눌러 시작하세요. <button onClick={home}>기사 고르기</button></p>}
      {!!folders.length && <small>한국 시간 기준입니다. 서버가 꺼져 있었다면 같은 날 다시 켤 때 확인합니다. 발행일과 주소가 없는 글은 제외합니다.</small>}
      {selected.map(f=><section key={f.id} className="folder-row">
        <header><h2>{f.name} <small>기사 {f.articles.length}건</small></h2><UpdateControls desk={desk} folder={f}/></header>
        {f.last_run && <small role="status">마지막 조회 {f.last_run.slice(0,16).replace('T',' ')} · 확인 {f.checked.length}곳
          {f.failed.length>0 && ` · 연결 실패: ${f.failed.join(', ')}`}</small>}
        {!news && (f.articles.length ? <ol>{f.articles.map(a=><li key={a.id}>
          <button onClick={()=>read(a)}>{a.title}</button>
          <button disabled={!!desk.busy} onClick={()=>desk.change(`${f.id}/save`,{article_id:a.id,sample:a.sample,saved:false})}>폴더에서 빼기</button>
        </li>)}</ol> : <button onClick={home}>첫 기사 고르기 <ArrowUpRight/></button>)}
      </section>)}
      {news && !!folders.length && !entries.length && <p role="status">{selected.some(f=>f.checked.length)?'확인한 자료에서 새 후보가 나오지 않았습니다.':'기사를 담은 폴더에서 ‘지금 확인’을 눌러 주세요.'}</p>}
      {news && entries.map(({item,source,folder})=><article key={item.article_id+item.url} className="dispatch">
        <div><small>{folder.name} · 그때 {source?.published_at.slice(0,10)}</small>
          {source && <button onClick={()=>read(source)}>{source.title}</button>}</div>
        <div><small>{item.published_at.slice(0,10)} · {item.outlet} · 대조 후보</small>
          <h2><a href={item.url} target="_blank" rel="noreferrer">{item.title} <ArrowUpRight/></a></h2>
          <p>{item.reason}</p><button onClick={()=>analyze(item.url)}>이 소식 분석하기</button></div>
      </article>)}
    </>}
  </main>
}
