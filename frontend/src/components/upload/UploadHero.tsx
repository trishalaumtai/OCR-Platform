import { FileText, ScanText, Sheet, Sparkles } from 'lucide-react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

/**
 * Bold welcome banner at the top of the upload page.
 * The AKAL accent wash (sand → peach) with ink text: warm, pastel, and never a dark band.
 */
export function UploadHero() {
  const { t } = useTranslation()
  return (
    <section className="accent-wash relative overflow-hidden rounded-card px-6 py-7 text-ink shadow-soft ring-1 ring-white/70 sm:px-8 sm:py-8">
      {/* Sand ring + dot motif — the one hero that carries it. */}
      <span
        aria-hidden
        className="pointer-events-none absolute -top-24 -right-20 size-72 rounded-full border border-white/50 bg-white/15"
      />
      <span
        aria-hidden
        className="pointer-events-none absolute -right-10 -bottom-28 size-72 rounded-full border border-gold/20"
      />
      <span
        aria-hidden
        className="pointer-events-none absolute top-8 right-24 size-3 rounded-full bg-gold/40"
      />

      <div className="relative flex items-center gap-6">
        <div className="max-w-xl">
          <p className="inline-flex items-center gap-1.5 rounded-full bg-surface/70 px-3 py-1 text-[11px] font-bold tracking-[0.14em] text-bronze uppercase">
            <Sparkles className="size-3.5" aria-hidden /> {t('upload.hero.badge')}
          </p>
          <h1 className="mt-3 text-[28px] leading-[1.12] font-extrabold tracking-[-0.02em] text-ink sm:text-[34px]">
            {t('upload.hero.title')}
          </h1>
          <p className="mt-2 max-w-md text-sm font-medium text-body sm:text-base">
            {t('upload.hero.subtitle')}
          </p>
        </div>

        {/* Illustration: a stack of document cards. Hidden on small screens. */}
        <div className="relative ml-auto hidden h-32 w-56 shrink-0 md:block" aria-hidden>
          <HeroCard className="top-6 left-0 -rotate-6" icon={<Sheet className="size-6" />} />
          <HeroCard className="top-0 left-16 rotate-3" icon={<FileText className="size-6" />} />
          <span className="absolute top-14 left-36 flex size-14 items-center justify-center rounded-[18px] bg-surface text-bronze shadow-soft">
            <ScanText className="size-7" />
          </span>
        </div>
      </div>
    </section>
  )
}

function HeroCard({ className, icon }: { className: string; icon: ReactNode }) {
  return (
    <span
      className={`absolute flex h-28 w-20 flex-col gap-1.5 rounded-[18px] bg-surface/95 p-2.5 text-gold shadow-soft ${className}`}
    >
      {icon}
      <span className="h-1.5 w-full rounded-full bg-pastel-sand" />
      <span className="h-1.5 w-4/5 rounded-full bg-pastel-sand" />
      <span className="h-1.5 w-full rounded-full bg-pastel-sand" />
      <span className="h-1.5 w-3/5 rounded-full bg-pastel-sand" />
    </span>
  )
}
