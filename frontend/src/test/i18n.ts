/** Renders translation messages with the real dictionaries, so tests check the actual wording. */
import i18n, { type Message } from '../i18n/i18n'

export const inEnglish = (message: Message | null) =>
  message === null ? null : i18n.getFixedT('en')(message.key, message.values ?? {})

export const inMalay = (message: Message | null) =>
  message === null ? null : i18n.getFixedT('ms')(message.key, message.values ?? {})
