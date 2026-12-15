import { FileText, ScanText, Sheet, Sparkles } from 'lucide-react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

/**
 * Bold welcome banner at the top of the upload page.
 * The liveliest surface in the app: peach → rose → lilac → sky with overlapping pastel shapes,
 * a contrasting lilac ring and a coloured eyebrow chip. Ink text, never a dark band.
 */
export function UploadHero() {
  const { t } = useTranslation()
  return (
    <section className="hero-wash relative overflow-hidden rounded-card px-6 py-7 text-ink shadow-soft ring-1 ring-white/80 sm:px-8 sm:py-9">
      {/* Overlapping pastel blobs and the ring motif, in contrasting hues. */}
      <span
        aria-hidden
        className="pointer-events-none absolute -top-28 -right-24 size-80 rounded-full bg-pastel-rose/70 ring-[3px] ring-white/50"
      />
      <span
        aria-hidden
        className="pointer-events-none absolute -top-8 right-28 size-24 rotate-12 rounded-[42%] bg-pastel-butter/80"
      />
      <span
        aria-hidden
        className="pointer-events-none absolute -right-16 -bottom-32 size-72 rounded-full bg-pastel-sky/70 ring-2 ring-white/40"
      />
      <span
        aria-hidden
        className="pointer-events-none absolute -bottom-24 right-44 size-48 rounded-full bg-pastel-lilac/60"
      />
      <span
        aria-hidden
        className="pointer-events-none absolute -bottom-14 left-1/2 size-28 rounded-full bg-pastel-mint/60"
      />
      <span
        aria-hidden
        className="pointer-events-none absolute top-14 right-64 size-20 rounded-full border-2 border-lilac-mid/60"
      />
      <span
        aria-hidden
        className="pointer-events-none absolute top-9 right-52 size-2.5 rounded-full bg-peach-mid"
      />
      <span
        aria-hidden
        className="pointer-events-none absolute bottom-10 right-72 size-2 rounded-full bg-periwinkle-mid"
      />

      <div className="relative flex items-center gap-6">
        <div className="max-w-xl">
          <p className="inline-flex items-center gap-1.5 rounded-full bg-pastel-rose px-3 py-1 text-[11px] font-bold tracking-[0.14em] text-rose-ink uppercase ring-1 ring-rose-mid/70 shadow-soft-sm">
            <Sparkles className="size-3.5 text-rose-ink" aria-hidden /> {t('upload.hero.badge')}
          </p>
          <h1 className="mt-3 text-[28px] leading-[1.12] font-extrabold tracking-[-0.02em] text-ink sm:text-[34px]">
            {t('upload.hero.title')}
          </h1>
          <p className="mt-2 max-w-md text-sm font-medium text-body sm:text-base">
            {t('upload.hero.subtitle')}
          </p>
          {/* Decorative colour swatches: the pastel range used across the app. */}
          <span aria-hidden className="mt-4 flex items-center gap-1.5">
            <span className="h-1.5 w-9 rounded-full bg-peach-mid" />
            <span className="h-1.5 w-6 rounded-full bg-rose-mid" />
            <span className="h-1.5 w-7 rounded-full bg-lilac-mid" />
            <span className="h-1.5 w-5 rounded-full bg-sky-mid" />
            <span className="h-1.5 w-6 rounded-full bg-mint-mid" />
          </span>
        </div>

        {/* Illustration: a stack of document cards. Hidden on small screens. */}
        <div className="relative ml-auto hidden h-32 w-56 shrink-0 md:block" aria-hidden>
          <HeroCard
            className="top-6 left-0 -rotate-6 bg-linear-to-b from-pastel-peach/80 to-surface"
            icon={<Sheet className="size-6" />}
            iconClass="bg-pastel-apricot text-apricot-ink ring-1 ring-apricot-mid/60"
            lines={['bg-rose-mid/80', 'bg-sky-mid/80', 'bg-sage-mid/80', 'bg-butter-mid/90']}
          />
          <HeroCard
            className="top-0 left-16 rotate-3 bg-linear-to-b from-pastel-sky/80 to-surface"
            icon={<FileText className="size-6" />}
            iconClass="bg-pastel-lilac text-lilac-ink ring-1 ring-lilac-mid/60"
            lines={['bg-butter-mid/90', 'bg-rose-mid/80', 'bg-lilac-mid/80', 'bg-peach-mid/80']}
          />
          <span className="absolute top-14 left-36 flex size-14 items-center justify-center rounded-[18px] bg-linear-to-br from-pastel-periwinkle via-pastel-sky to-pastel-mint text-lilac-ink shadow-soft ring-2 ring-white/80">
            <ScanText className="size-7" />
          </span>
          <span className="absolute top-9 left-48 size-2 rounded-full bg-rose-mid" />
          <span className="absolute bottom-1 left-10 size-1.5 rounded-full bg-sky-mid" />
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
