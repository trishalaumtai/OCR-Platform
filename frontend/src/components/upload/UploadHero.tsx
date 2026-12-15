import { FileText, ScanText, Sheet, Sparkles } from 'lucide-react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

/**
 * Welcome banner at the top of the upload page: one faint peach tint (a warm off-white block),
 * white document cards and flat pastel icon tiles. Ink text, never a dark band and no gradient.
 */
export function UploadHero() {
  const { t } = useTranslation()
  return (
    <section className="relative overflow-hidden rounded-card border border-line bg-wash-peach px-6 py-7 text-ink shadow-soft sm:px-8 sm:py-9">
      <div className="relative flex items-center gap-6">
        <div className="max-w-xl">
          <p className="inline-flex items-center gap-1.5 rounded-full bg-amber-light px-3 py-1 text-[11px] font-bold tracking-[0.14em] text-brown-deep uppercase ring-1 ring-amber/50">
            <Sparkles className="size-3.5 text-bronze-strong" aria-hidden /> {t('upload.hero.badge')}
          </p>
          <h1 className="mt-3 text-[28px] leading-[1.12] font-extrabold tracking-[-0.02em] text-ink sm:text-[34px]">
            {t('upload.hero.title')}
          </h1>
          <p className="mt-2 max-w-md text-sm font-medium text-body sm:text-base">
            {t('upload.hero.subtitle')}
          </p>
        </div>

        {/* Illustration: a stack of white document cards with flat pastel tiles. Hidden on phones. */}
        <div className="relative ml-auto hidden h-32 w-56 shrink-0 md:block" aria-hidden>
          <HeroCard
            className="top-6 left-0 -rotate-6 bg-surface"
            icon={<Sheet className="size-6" />}
            iconClass="bg-pastel-apricot text-apricot-ink ring-1 ring-apricot-mid/50"
            lines={['bg-rose-mid/70', 'bg-sky-mid/70', 'bg-sage-mid/70', 'bg-butter-mid/80']}
          />
          <HeroCard
            className="top-0 left-16 rotate-3 bg-surface"
            icon={<FileText className="size-6" />}
            iconClass="bg-pastel-lilac text-lilac-ink ring-1 ring-lilac-mid/50"
            lines={['bg-butter-mid/80', 'bg-rose-mid/70', 'bg-lilac-mid/70', 'bg-peach-mid/70']}
          />
          <span className="absolute top-14 left-36 flex size-14 items-center justify-center rounded-[18px] bg-pastel-sage text-sage-ink shadow-soft-sm ring-2 ring-white/80">
            <ScanText className="size-7" />
          </span>
        </div>
      </div>
    </section>
  )
}

function HeroCard({
  className,
  icon,
  iconClass,
  lines,
}: {
  className: string
  icon: ReactNode
  iconClass: string
  lines: [string, string, string, string]
}) {
  return (
    <span
      className={`absolute flex h-28 w-20 flex-col gap-1.5 rounded-[18px] p-2.5 shadow-soft ring-1 ring-white/70 ${className}`}
    >
      <span className={`flex size-8 items-center justify-center rounded-[10px] ${iconClass}`}>
        {icon}
      </span>
      {lines.map((line, i) => (
        <span
          key={i}
          className={`h-1.5 rounded-full ${line} ${i === 3 ? 'w-3/5' : i === 1 ? 'w-4/5' : 'w-full'}`}
        />
      ))}
    </span>
  )
}
