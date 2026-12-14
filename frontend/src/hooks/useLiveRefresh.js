import { useEffect, useRef } from 'react'
import { useLive } from '../context/LiveContext'

/** Call `fn` (debounced) when a live event of one of `types` arrives. Types ending in '.' match a prefix. */
export default function useLiveRefresh(fn, { types, match } = {}) {
  const { subscribe } = useLive()
  const fnRef = useRef(fn)
  const typesRef = useRef(types)
  const matchRef = useRef(match)
  fnRef.current = fn
  typesRef.current = types
  matchRef.current = match

  useEffect(() => {
    let timer
    const off = subscribe((msg) => {
      const ts = typesRef.current
      if (ts && !ts.some((t) => msg.type === t || (t.endsWith('.') && msg.type?.startsWith(t)))) return
      if (matchRef.current && !matchRef.current(msg)) return
      clearTimeout(timer)
      timer = setTimeout(() => fnRef.current(), 600)
    })
    return () => { off(); clearTimeout(timer) }
  }, [subscribe])
}