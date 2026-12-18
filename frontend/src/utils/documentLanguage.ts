import type { Language } from '../i18n/i18n'

/*
 * The same rough test as the backend's detect_language (app/services/ai_tools/text.py): which
 * language's common short words appear more often. Used only to pick a sensible default, such as
 * translating into the other language (finding 3.4); keep the two word lists in step.
 */
const EN_STOP = new Set(
  (
    'a an the and or but of to in on at by for with from as is are was were be been being it its this that these ' +
    'those there here which who whom what when where why how not no do does did done have has had will would can ' +
    'could should may might must shall i you he she we they me him her us them my your his our their if then than ' +
    'so such into onto over under about after before also only very more most any all each other some'
  ).split(' '),
)
const MS_STOP = new Set(
  (
    'dan yang di ke dari untuk dengan ini itu dalam pada adalah ialah oleh atau kepada bagi telah akan tidak bukan ' +
    'juga sudah belum boleh dapat ada iaitu serta seperti antara apabila jika kerana tetapi namun lagi masih para ' +
    'saya anda kami kita mereka dia ia beliau nya pun lah sebagai secara hingga sehingga supaya agar bahawa'
  ).split(' '),
)

export function detectLanguage(text: string): Language | 'other' {
  const words = text.toLocaleLowerCase().match(/[\p{L}\p{N}_]+/gu) ?? []
  let en = 0
  let ms = 0
  for (const word of words) {
    if (EN_STOP.has(word)) en++
    if (MS_STOP.has(word)) ms++
  }
  if (Math.max(en, ms) < Math.max(3, words.length * 0.05) || en === ms) return 'other'
  return en > ms ? 'en' : 'ms'
}

/** The language to translate into by default: the other one from the document's own. */
export function defaultTranslationTarget(text: string, interfaceLanguage: Language): Language {
  const source = detectLanguage(text)
  if (source === 'en') return 'ms'
  if (source === 'ms') return 'en'
  return interfaceLanguage === 'ms' ? 'en' : 'ms'
}
