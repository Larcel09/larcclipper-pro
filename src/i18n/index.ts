import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import { idLocale } from './locales/id';
import { enLocale } from './locales/en';

if (!i18n.isInitialized) {
  i18n.use(initReactI18next).init({
    resources: {
      en: { translation: enLocale },
      id: { translation: idLocale }
    },
    lng: 'en',
    fallbackLng: 'en',
    interpolation: {
      escapeValue: false
    }
  });
}

export default i18n;
