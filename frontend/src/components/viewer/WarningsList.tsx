import type { PlainWarning } from '../../utils/plainLanguage'
import { useTranslation } from 'react-i18next'
import { translate } from '../../i18n/i18n'
import { describePageList } from '../../utils/resultPages'
import { Alert } from '../common/Alert'

/**
 * The "things to check" summary at the top of the review page.
 *
 * Page-specific warnings are shown on their own page (PageResult); here the reader sees which
 * pages need a look, with a button to jump to each, plus any warnings about the whole document.
 * Wording comes from utils/plainLanguage.ts; the service's original text is under Technical details.
 */
export function WarningsList({
  documentWarnings,
  attentionPages,
  currentPage,
  onGoToPage,
  showDetails,
}: {
  documentWarnings: PlainWarning[]
  /** Zero-based pages with warnings or a quality other than "looks good". */
  attentionPages: number[]
  currentPage: number
  onGoToPage: (pageIndex: number) => void
  showDetails: boolean
}) {
  const { t } = useTranslation()
  if (documentWarnings.length === 0 && attentionPages.length === 0) return null

  return (
    <Alert
      variant="warning"
      title={
        attentionPages.length > 0
          ? t('review.warnings.checkPages', {
              pages: translate(t, describePageList(attentionPages)),
            })
          : t('review.warnings.oneThing')
      }
    >
      {attentionPages.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span>{t('review.warnings.mayBeWrong', { count: attentionPages.length })}</span>
          {attentionPages.map((index) => (
            <button
              key={index}
              type="button"
              onClick={() => onGoToPage(index)}
              aria-current={index === currentPage ? 'page' : undefined}
              className="rounded-full border border-butter-ink/30 bg-surface px-3 py-1 text-xs font-bold text-butter-ink transition hover:bg-pastel-butter aria-[current=page]:bg-pastel-butter aria-[current=page]:ring-1 aria-[current=page]:ring-butter-ink/30"
            >
              {t('review.warnings.goToPage', { page: index + 1 })}
            </button>
          ))}
        </div>
      )}
      {documentWarnings.length > 0 && (
        <ul className="mt-1 list-disc space-y-0.5 pl-4">
          {documentWarnings.map((item, i) => (
            <li key={i}>
              {translate(t, item.message)}
              {showDetails && (
                <span className="block font-mono text-[11px] opacity-70">{item.original}</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </Alert>
  )
}
