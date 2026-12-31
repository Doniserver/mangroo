import { useEffect, useState, type ReactNode } from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import { Command } from 'cmdk'
import { ArrowRight, Clock3, Moon, Search, Sun, X } from 'lucide-react'
import { Button } from './ui/button'
import { samples, snapshot, type Analysis, type Recent } from '../api'
import './Home.css'

type Props = { input?:string; search:(input:string)=>void; openSample:(input:string)=>void; history:Recent[]; error:string; storm?:ReactNode; home:boolean; children:ReactNode; archive:ReactNode; front:ReactNode }

function SampleShelf({openSample}: Pick<Props,'openSample'>) {
  const [articles,setArticles] = useState<Analysis[] | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    const {signal} = controller
    snapshot(signal).then(({analyses}) => {
      if (!signal.aborted) setArticles(analyses)
    }).catch(() => {
      if (!signal.aborted) setArticles([])
    })
    return () => controller.abort()
  }, [])

  return <section className="home-shelf" aria-labelledby="sample-title">
    <div className="home-heading">
      <h2 id="sample-title">심층 독해</h2>
      <small>저장된 분석과 발표 보기</small>
    </div>
    {articles === null ? <p role="status">예시 기사를 불러오고 있습니다.</p>
      : !articles.length ? <p role="status">저장된 예시 기사를 불러올 수 없습니다.</p>
      : <ol>{articles.map(({article,claims,sources,id,input},i) => {
        const publisher = article.sitename || article.domain
        const suffix = [` | ${publisher}`,` - ${publisher}`].find(end => article.title.endsWith(end))
        const date = article.published_at.slice(0,10)
        return <li key={id}>
          <button className="home-story" onClick={() => openSample(input)}>
            <span className="home-number" aria-hidden="true">[{i+1}]</span>
            <span className="home-byline">{publisher}<time dateTime={date}>{date.replaceAll('-','.')}</time></span>
            <strong>{suffix ? article.title.slice(0,-suffix.length) : article.title}</strong>
            <span className="home-counts">주장 {claims.length}개 <span>출처 {sources.length}개</span></span>
            <ArrowRight aria-hidden="true"/>
          </button>
        </li>
      })}</ol>}
  </section>
}

export default function SearchHeader({input,search,openSample,history,error,storm,home,children,archive,front}:Props) {
  const [draft,setDraft] = useState('')
  const [panel,setPanel] = useState(false)
  const [theme,setTheme] = useState(() => localStorage.getItem('theme')==='dark'?'dark':'light')
  useEffect(() => {
    document.documentElement.dataset.theme = theme
    localStorage.setItem('theme', theme)
  }, [theme])
  useEffect(() => {
    function key(e:KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase()==='k') {
        e.preventDefault()
        setPanel(open => !open)
      }
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [])
  function open(text:string) {
    setPanel(false)
    setDraft(text)
    search(text)
  }
  function readSaved(text:string) {
    setPanel(false)
    setDraft('')
    openSample(text)
  }
  function reopen(text:string) {
    if (samples.some(([,url]) => url === text)) readSaved(text)
    else open(text)
  }
  const form = <form className="finder" role="search" onSubmit={e => { e.preventDefault(); if (draft.trim()) open(draft.trim()) }}>
    <Search aria-hidden="true"/>
    <textarea rows={1} aria-label="기사 주소, 본문 또는 주제" placeholder={input ? '주소, 본문, 주제' : '기사 주소, 본문 또는 주제'} maxLength={30000}
      value={draft} onChange={e => setDraft(e.target.value)} onKeyDown={e => {
        if (e.key==='Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); e.currentTarget.form?.requestSubmit() }
      }}/>
    <Button size="icon" aria-label="분석하기" disabled={!draft.trim()}><ArrowRight aria-hidden="true"/></Button>
  </form>
  return <>
    <Dialog.Root open={panel} onOpenChange={setPanel}>
    <header className="topbar compact reader-bar" data-topbar>
      <nav aria-label="망루 메뉴">
        <button className="brand" onClick={() => open('')} aria-label="망루 홈"><img src="/tower.svg" alt=""/><span>망루</span></button>
        {children}
        {form}
        <div className="tools">
          <Dialog.Trigger aria-label="최근 기록" title="최근 기록" aria-keyshortcuts="Control+k Meta+k"><Clock3/></Dialog.Trigger>
          {storm}
          <button aria-label={theme==='dark' ? '밝은 화면으로 전환' : '어두운 화면으로 전환'} onClick={() => setTheme(theme==='dark' ? 'light' : 'dark')}>
            {theme==='dark' ? <Sun/> : <Moon/>}<span>{theme==='dark'?'라이트':'다크'}</span>
          </button>
        </div>
      </nav>
    </header>
    {!home && error && <p className="reader-error" role="alert">{error}</p>}
    {home && <main className="home-page">
      {front}
      {archive}
      {error && <p className="reader-error" role="alert">{error}</p>}
      <SampleShelf openSample={readSaved}/>
      {history.length > 0 && <section className="home-shelf" aria-labelledby="recent-title">
        <div className="home-heading">
          <h2 id="recent-title">최근 기록</h2>
          <button onClick={() => setPanel(true)}>전체 보기 <ArrowRight aria-hidden="true"/></button>
        </div>
        <ul>{history.slice(0,3).map(item => <li key={item.id}>
          <button className="home-recent" onClick={() => reopen(item.input)}>{item.title}<ArrowRight aria-hidden="true"/></button>
        </li>)}</ul>
      </section>}
    </main>}
      <Dialog.Portal>
        <Dialog.Overlay className="shade"/>
        <Dialog.Content className="drawer" aria-describedby={undefined}>
          <Dialog.Close className="close" aria-label="닫기"><X/></Dialog.Close>
          <Dialog.Title>최근 기록</Dialog.Title>
          <Command label="최근 읽은 기사">
            <Command.Input placeholder="기록에서 찾기"/>
            <Command.List>
              <Command.Empty>{history.length ? '일치하는 기록이 없습니다.' : '아직 읽은 기사가 없습니다.'}</Command.Empty>
              {history.map(item => <Command.Item key={item.id} value={item.title+' '+item.id} onSelect={() => reopen(item.input)}>{item.title}</Command.Item>)}
            </Command.List>
          </Command>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  </>
}
