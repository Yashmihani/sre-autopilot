import { useEffect } from 'react'

export default function useClickOutside(ref, handler) {
  useEffect(() => {
    const on = (e) => { if (ref.current && !ref.current.contains(e.target)) handler() }
    document.addEventListener('mousedown', on)
    return () => document.removeEventListener('mousedown', on)
  }, [ref, handler])
}