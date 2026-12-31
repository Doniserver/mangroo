import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowRight, ArrowUpRight, Check, NotebookPen, RefreshCw, Search, X } from 'lucide-react'
import { samples, snapshot, sourceItem, TIMEOUT, type Source, type PressItem } from '../api'
import type { JournalSeed } from './PressJournal'
import './PressDesk.css'

type Hit = PressItem & {reason?:string}
type Edition = {items:Hit[]; total:number; matched:number; indexed?:number}
type Selection = {query:string; items:PressItem[]; semantic?:boolean}
type Actions = {onRead:(url:string)=>void; onJournal:(seed:JournalSeed)=>void}

function clipping({excerpt,...source}:PressItem) {
  return {...source,quote:excerpt || source.title}
}

function usePress(query:string,limit:number,semantic=false,front=false) {
  const [data,setData] = useState<{key:string;edition?:Edition;notice:string}>()
  const [refreshing,setRefreshing] = useState(false)
  const key=new URLSearchParams({q:query,limit:String(limit),semantic:String(semantic),front:String(front)}).toString()
  const current = useRef<AbortController|null>(null)
  const load=useCallback((refresh=false)=>{
    current.current?.abort()
    const request = new AbortController()
    current.current=request
    fetchEdition(key,semantic,refresh,request.signal).then(result=>{
      if(request.signal.aborted) return
      setData({key,...result})
      setRefreshing(false)
    })
  },[key,semantic])
  useEffect(()=>{
    load()
    return ()=>current.current?.abort()
  },[load])
  const ready=data?.key===key
  return {edition:ready?data.edition:undefined,notice:ready?data.notice:'',busy:refreshing?'수집 중':ready?'':'검색 중',load:()=>{setRefreshing(true);load(true)}}
}

async function fetchEdition(key:string,semantic:boolean,refresh:boolean,signal:AbortSignal) {
    let notice=''
    try {
      if(refresh) {
        try {
          const r=await fetch('/api/v2/press/refresh',{method:'POST',signal:AbortSignal.any([signal,AbortSignal.timeout(30000)])})
          if(!r.ok) throw Error()
        } catch {
          if(signal.aborted) return {notice}
          notice='갱신 여부를 확인할 수 없어 저장된 목록을 다시 읽었습니다.'
        }
      }
      const response=await fetch(`/api/v2/press?${key}`,{cache:'no-store',mode:'same-origin',redirect:'error',signal:AbortSignal.any([signal,AbortSignal.timeout(semantic?11000:TIMEOUT.network)])})
      if(!response.ok) throw Error()
      const edition:Edition=await response.json()
      return {edition,notice}
    } catch {
      return {notice:'보도 목록을 불러오지 못했습니다. 저장된 특집은 계속 읽을 수 있습니다.'}
    }
}

function WeatherPrint() {
  return <svg className="weather-print" viewBox="0 0 560 270" aria-hidden="true">
    <defs>
      <pattern id="press-lines" width="4" height="4" patternUnits="userSpaceOnUse" patternTransform="rotate(33)">
        <path stroke="currentColor" d="M0 0V4" strokeWidth="2"/>
      </pattern>
      <pattern id="press-chip" width="18" height="16" patternUnits="userSpaceOnUse">
        <path d="M1 1H17V15H1Z" fill="var(--paper)" stroke="currentColor"/>
        <path fill="url(#press-lines)" d="M2 2H16V14H2Z"/>
      </pattern>
    </defs>
    <g transform="translate(295 144)">
      {Array.from({length:112},(_,i)=><path key={i} transform={`rotate(${360*i/112})`} d={`M0 -91V-${i%4===0?163:126}`} stroke="var(--press-red)" strokeWidth={i%4===0?1.5:.65}/>)}
      <circle r="83" fill="var(--press-red)"/>
    </g>
    <path d="M8 148H118C120 121 149 111 168 123C185 70 250 88 251 127C268 122 284 132 289 148H364M90 156H316M33 164H216M355 95H394C403 68 433 72 441 81C460 48 512 61 512 95H559" fill="var(--paper)" stroke="currentColor" strokeWidth="1.6"/>
    <path d="M118 148C120 121 149 111 168 123C185 70 250 88 251 127C268 122 284 132 289 148ZM394 95C403 68 433 72 441 81C460 48 512 61 512 95Z" fill="url(#press-lines)"/>
    <g fill="currentColor">
      <path d="M0 259V222H31V201H74V249H93V188H102V244H119V177H131V246H143V210L180 188V215L216 192V222H398V239H438V207H495V227H528V213H560V270H0Z"/>
      <path d="M443 228V127H453V228M500 228V153H508V228"/>
    </g>
    <g stroke="currentColor" fill="none" strokeWidth="2">
      <path d="M355 141H517L447 121L356 141L387 150H513L498 141M389 149V189M464 168H551L505 146L471 168M457 168V213"/>
    </g>
    <path d="M219 270V206L243 172H320L342 206V270Z" fill="url(#press-chip)" stroke="currentColor" strokeWidth="3" transform="rotate(-13 280 225)"/>
    <path d="M0 264H560M0 255H190M375 255H560" stroke="var(--paper)"/>
  </svg>
}

function coverPair(sources:Source[]) {
  const first=sources.find(s=>s.url===samples[0][1])
  const second=sources.find(s=>s.domain==='segye.com' && s.title.includes('배터리·조선'))
  const a=first?.text.match(/배터리와 조선[^\n.]*대체로 맑음[^\n.]*\./)?.[0]
  const b=second?.text.match(/11개 업종 중 ‘맑음’[^.]*\. 배터리[^.]*\./)?.[0]
  return first && second && a && b ? [{...sourceItem(first),excerpt:a},{...sourceItem(second),publisher:'세계일보',excerpt:b}] : []
}

export function FrontPage({onRead,onCompare,onJournal}:Actions & {onCompare:(query:string,items?:PressItem[])=>void}) {
  const {edition,notice,busy}=usePress('',5,false,true)
  const [pair,setPair]=useState<PressItem[]>([])
  const [proof,showProof]=useState(false)
  const [term,setTerm]=useState('')
  useEffect(()=>{
    const request=new AbortController()
    snapshot(request.signal).then(data=>{
      const issue=data.analyses.find(a=>a.article.url===samples[0][1])
      if(issue && !request.signal.aborted) setPair(coverPair(issue.sources))
    }).catch(()=>{})
    return ()=>request.abort()
  },[])
  return <section className="press-front">
    <div className="press-lead">
      {pair.length===2 ? <>
        <div className="press-meta"><b>제목 대조 특집</b><time>{pair[0].date.slice(0,10).replaceAll('-','.')}</time></div>
        <h1>‘맑음’은 한 업종일까,<br/>세 업종일까?</h1>
        <WeatherPrint/>
        <div className="press-cuts">{pair.map(item=><div key={item.url}>
          <b>{item.publisher}</b>
          <a href={item.url} target="_blank" rel="noreferrer">{item.title.split(' | ')[0]} <ArrowUpRight/></a>
          {proof && <blockquote>{item.excerpt}</blockquote>}
        </div>)}</div>
        {proof && <p className="press-note">두 본문 모두 배터리와 조선은 ‘대체로 맑음’으로 분류합니다. 같은 대한상의 전망을 인용한 보도라서 독립된 두 예측은 아닙니다.</p>}
        <div className="press-actions">
          <button className="press-primary" aria-expanded={proof} onClick={()=>showProof(!proof)}>{proof?'본문 접기':'본문에서 확인'} <ArrowRight/></button>
          <button onClick={()=>onRead(pair[0].url)}>도표로 읽기</button>
          <button onClick={()=>onCompare('반도체',pair)}>두 기사 비교</button>
          {proof && <button onClick={()=>onJournal({...clipping(pair[0]),related:clipping(pair[1])})}><NotebookPen/>저널에 쓰기</button>}
        </div>
      </> : <><h1>한 사건을 다룬<br/>두 기사를 고르세요.</h1><WeatherPrint/><button className="press-primary" onClick={()=>onCompare('')}>기사 비교 열기 <ArrowRight/></button></>}
    </div>
    <aside>
      <div className="press-meta"><h2>주제별 보도</h2><small>{edition && `비교 후보 ${edition.total.toLocaleString()}건`}</small></div>
      <form onSubmit={e=>{e.preventDefault();onCompare(term.trim())}} className="press-find">
        <input aria-label="수집 기사 검색" placeholder="주제나 문구로 기사 찾기" maxLength={100} value={term} onChange={e=>setTerm(e.target.value)}/>
        <button aria-label="비교 자료 검색"><Search/></button>
      </form>
      <p role="status">{busy || notice || (edition && !edition.total?'비교 화면에서 기사를 받아 오세요.':'')}</p>
      {edition?.items.map(item=><button className="press-wire" key={item.url} onClick={()=>onCompare('',[item])}>
        <small>{item.publisher} <time>{item.date.slice(0,10)}</time></small>
        {item.title}
      </button>)}
      <button className="press-more" onClick={()=>onCompare('')}>선별 이유와 전체 보도 보기 <ArrowRight/></button>
    </aside>
  </section>
}

function Reason({item}:{item:Hit}) {
  return item.reason && <details className="press-reason"><summary>선별 이유</summary>{item.reason}</details>
}

export function RelatedPress({article,sources,onCompare}:{article:PressItem;sources:Source[];onCompare:(query:string,items:PressItem[],semantic:boolean)=>void}) {
  const query=(article.title.trim() || article.excerpt.trim()).slice(0,180)
  const {edition,busy,notice}=usePress(query,30,true)
  const cited=new Set([article.url,...sources.map(source=>source.url)])
  const hits=edition?.items.filter(item=>!cited.has(item.url)).slice(0,5)
  const original={...article,excerpt:article.excerpt.trim().split('\n')[0]}
  return <section id="related" className="press-related" aria-labelledby="related-title">
    <div className="press-meta"><h2 id="related-title">선별 보도</h2>
      <button onClick={()=>onCompare(query,[original],true)}>다른 보도 찾기 <ArrowRight/></button>
    </div>
    <small>기사의 인용 출처를 제외한 관련 보도입니다. 제목을 눌러 읽던 기사와 비교하세요.</small>
    <p role="status">{busy || notice || (edition && !hits?.length?'관련 보도를 찾지 못했습니다.':'')}</p>
    {hits?.map(item=><div key={item.url}>
      <button className="press-wire" onClick={()=>onCompare(query,[original,item],true)}>
        <small>{item.publisher} <time>{item.date.slice(0,10)}</time></small>{item.title}
      </button>
      <Reason item={item}/>
    </div>)}
  </section>
}

function phrasePattern(term:string) {
  const start=/^\d/.test(term)?'(?<!\\d|\\d[.,])':''
  const end=/%$/.test(term)?'(?![pP])':/\d$/.test(term)?'(?!\\d|[.,]\\d)':''
  return new RegExp(`${start}(${term.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')})${end}`)
}

function Highlight({text,pattern}:{text:string;pattern?:RegExp}) {
  if(!pattern) return text
  return text.split(pattern).map((part,i)=>i%2?<mark key={i}>{part}</mark>:part)
}

function figures(item:PressItem) {
  return [...new Set(`${item.title}\n${item.excerpt}`.match(/\d[\d,]*(?:\.\d+)?(?:천\d+)?\s*(?:조원|억원|억달러|만원|달러|원|%p?|배|위|개|명|년|개월|건|톤)/g) || [])]
}

export function PressDesk({selection,select,onJournal,onRead}:Actions & {selection:Selection;select:(value:Selection)=>void}) {
  const {items,query,semantic}=selection
  const {edition,busy,notice,load}=usePress(query,30,semantic)
  const [term,setTerm]=useState(query)
  const [check,setCheck]=useState('')
  const [publisher,setPublisher]=useState('')
  const sources=[...new Set(edition?.items.map(row=>row.publisher))]
  const results=edition?.items.filter(row=>!publisher || row.publisher===publisher)
  const needle=check.trim()
  const pattern=needle?phrasePattern(needle):undefined
  function search(value:string) {
    setPublisher('')
    setTerm(value)
    select({...selection,query:value})
  }
  function toggle(item:PressItem) {
    const next=items.some(other=>other.url===item.url)?items.filter(other=>other.url!==item.url):[...items.slice(0,1),item]
    select({...selection,items:next})
  }
  return <main className="press-desk">
    <div className="press-meta"><h1>기사 비교</h1>
      <button disabled={!!busy} onClick={()=>{setPublisher('');load()}}><RefreshCw/>새 기사 받기</button>
    </div>
    <div className="press-grid">
      <aside>
        <form className="press-find" onSubmit={e=>{e.preventDefault();search(term.trim())}}>
          <input type="search" aria-label="기사 색인 검색" value={term} maxLength={180} onChange={e=>setTerm(e.target.value)} placeholder="제목이나 발췌 검색"/>
          <button aria-label="검색 실행"><Search/></button>
        </form>
        <label className="press-mode"><input type="checkbox" checked={!!semantic} onChange={e=>{setPublisher('');select({...selection,semantic:e.target.checked,query:term.trim()})}}/> 뜻이 비슷한 기사도 찾기</label>
        {semantic && !!query && edition && <small>{edition.indexed?`의미 색인 ${edition.indexed.toLocaleString()}건에서 관련 기사 추천`:'의미 색인을 사용할 수 없어 단어만 검색했습니다.'}</small>}
        <div className="press-meta">
          <small>{edition && `${edition.indexed?'단어 일치 ':''}${edition.matched.toLocaleString()}건 / ${results?.length}건 표시`}</small>
          <select aria-label="표시된 기사 매체 선택" value={publisher} onChange={e=>setPublisher(e.target.value)}>
            <option value="">전체 매체</option>{sources.map(s=><option key={s}>{s}</option>)}
          </select>
        </div>
        <p role="status">{busy || notice || (edition && !results?.length?'검색 결과가 없습니다. 검색어를 바꿔 보세요.':'')}</p>
        <div className="press-list">{results?.map(item=><div key={item.url}>
          <button className="press-wire" aria-pressed={items.some(a=>a.url===item.url)} onClick={()=>toggle(item)}>
            <small>{item.publisher} <time>{item.date.slice(0,10)}</time> {!item.excerpt && '제목만'} {items.some(a=>a.url===item.url) && <Check/>}</small>{item.title}
          </button>
          <Reason item={item}/>
        </div>)}</div>
      </aside>
      <section>
        {!items.length ? <div className="press-empty"><h2>어떤 보도를 대조할까요?</h2><p>기사 제목을 눌러 첫 보도를 고르세요. 다른 검색을 해도 선택한 기사는 남습니다.</p></div> : <>
          <div className="press-actions">
            <button className="press-primary" onClick={()=>onJournal({...clipping(items[0]),related:items[1]&&clipping(items[1])})}><NotebookPen/>저널에 쓰기</button>
            {items.length===2 && <button onClick={()=>select({...selection,items:[items[1],items[0]]})}>좌우 바꾸기</button>}
            <small>{items.length===2?'새로 고르면 두 번째 기사가 바뀝니다.':'목록에서 비교할 기사를 하나 더 고르세요.'}</small>
          </div>
          <form className="press-find" onSubmit={e=>{e.preventDefault();if(needle)search(needle)}}>
            <input aria-label="발췌에서 확인할 문구" placeholder="검증할 문구나 수치를 입력하세요" value={check} onChange={e=>setCheck(e.target.value)} maxLength={100}/>
            <button disabled={!needle}>다른 보도 찾기 <Search/></button>
          </form>
          <div className="press-pair">{items.map((item,i)=><article key={item.url}>
            <div className="press-meta"><b>{item.publisher}</b><time>{item.date.slice(0,10)}</time><button aria-label={`${i+1}번째 기사 빼기`} onClick={()=>toggle(item)}><X/></button></div>
            <h2><Highlight text={item.title} pattern={pattern}/></h2>
            <div className="press-numbers">{figures(item).map(n=><button key={n} aria-pressed={check===n} onClick={()=>setCheck(n)}>{n}</button>)}</div>
            {pattern && <strong role="status">{pattern.test(item.excerpt)?'발췌에 있음':pattern.test(item.title)?'제목에서만 확인':'저장 범위에서 미확인'}</strong>}
            <blockquote>{item.excerpt?<Highlight text={item.excerpt} pattern={pattern}/>:'제목만 수집된 기사입니다.'}</blockquote>
            <div className="press-actions">
              {/^https?:\/\//.test(item.url) && <><a href={item.url} target="_blank" rel="noreferrer">원문 <ArrowUpRight/></a>
              <button onClick={()=>onRead(item.url)}>심층 독해 <ArrowRight/></button></>}
            </div>
          </article>)}</div>
          <p className="press-note">표시된 제목과 발췌에서 같은 문구를 찾습니다. 같은 수치도 조사 시점과 단위가 다를 수 있습니다. 일치 여부는 사실 판정이 아닙니다.</p>
        </>}
      </section>
    </div>
  </main>
}
