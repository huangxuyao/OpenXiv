export default function BrandMark({ size }: { size: number }) {
  return <svg width={size} height={size} viewBox="0 0 32 32" fill="none" aria-hidden="true" focusable="false">
    <path d="M8.5 5.2C8.5 4.3 9.2 3.6 10.1 3.6H21.2L26.4 8.8V24.6C26.4 25.5 25.7 26.2 24.8 26.2H10.1C9.2 26.2 8.5 25.5 8.5 24.6V5.2Z" fill="currentColor" fillOpacity="0.10" stroke="currentColor" strokeOpacity="0.42" strokeWidth="1.35" strokeLinejoin="round" />
    <path d="M21 3.7V8.2C21 8.7 21.4 9.1 21.9 9.1H26.3" stroke="currentColor" strokeOpacity="0.55" strokeWidth="1.35" strokeLinecap="round" strokeLinejoin="round" />
    <path d="M5.6 12.2C9.4 12.2 12.6 15.1 15.8 18.8C19.0 22.5 22.0 25.8 25.8 25.8" stroke="currentColor" strokeWidth="2.35" strokeLinecap="round" />
    <path d="M22.8 12.2C18.6 14.8 13.8 19.8 7.0 26.6" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" />
    <circle cx="15.7" cy="18.8" r="1.7" fill="var(--bg-surface, #17181B)" stroke="currentColor" strokeWidth="1.25" />
  </svg>
}
