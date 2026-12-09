import { Link } from 'react-router'

import { Button } from '@/components/ui/button'

export function PlaceholderScreen({ title, text }: { title: string; text: string }) {
  return (
    <div className="flex flex-1 flex-col gap-4">
      <h1 className="text-[30px] leading-[1.15] font-semibold tracking-[-0.02em] text-ink">{title}</h1>
      <div className="flex flex-1 flex-col items-start gap-4 rounded-3xl bg-card p-8">
        <p className="text-[14px] text-muted-foreground">{text}</p>
        <p className="text-[14px] text-ink">Экран ещё не свёрстан.</p>
        <Button asChild size="pill">
          <Link to="/packages">К списку пакетов</Link>
        </Button>
      </div>
    </div>
  )
}
