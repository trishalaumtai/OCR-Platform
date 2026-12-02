import { FileText, ScanText, Sheet, Sparkles } from 'lucide-react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

/**
 * Bold welcome banner at the top of the upload page.
 * Golden gradient with dark brown text: white text would be unreadable on yellow.
 */
export function UploadHero() {
  const { t } = useTranslation()
  return (
    <section className="from-brand-400 via-brand-300 to-brand-300 md:to-brand-200 shadow-brand-500/25 text-brand-950 relative overflow-hidden rounded-3xl bg-linear-to-r px-6 py-6 shadow-xl sm:px-8 sm:py-7">
      {/* Decorative circles, like the soft shapes on the MTAI website. */}
      <span className="pointer-events-none absolute -top-16 right-24 hidden size-56 rounded-full bg-white/25 md:block" />
      <span className="bg-brand-500/15 pointer-events-none absolute -right-10 -bottom-20 hidden size-64 rounded-full md:block" />

      <div className="relative flex items-center gap-6">
        <div className="max-w-xl">
          <p className="inline-flex items-center gap-1.5 rounded-full bg-white/50 px-3 py-1 text-xs font-semibold tracking-wide uppercase">
            <Sparkles className="size-3.5" aria-hidden /> {t('upload.hero.badge')}
          </p>
          <h1 className="mt-3 text-2xl leading-tight font-extrabold tracking-tight sm:text-3xl">
            {t('upload.hero.title')}
          </h1>
          <p className="mt-2 text-sm font-medium sm:text-base">{t('upload.hero.subtitle')}</p>
        </div>

        {/* Illustration: a stack of document cards. Hidden on small screens. */}
        <div className="relative ml-auto hidden h-32 w-56 shrink-0 md:block" aria-hidden>
          <HeroCard className="top-6 left-0 -rotate-6" icon={<Sheet className="size-6" />} />
          <HeroCard className="top-0 left-16 rotate-3" icon={<FileText className="size-6" />} />
          <span className="text-brand-600 absolute top-14 left-36 flex size-14 items-center justify-center rounded-2xl bg-white shadow-lg">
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
      className={`text-brand-600 absolute flex h-28 w-20 flex-col gap-1.5 rounded-xl bg-white/95 p-2.5 shadow-lg ${className}`}
    >
      {icon}
      <span className="bg-brand-100 h-1.5 w-full rounded-full" />
      <span className="bg-brand-100 h-1.5 w-4/5 rounded-full" />
      <span className="bg-brand-100 h-1.5 w-full rounded-full" />
      <span className="bg-brand-100 h-1.5 w-3/5 rounded-full" />
    </span>
  )
}
