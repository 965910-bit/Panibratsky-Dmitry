// firebase-config.js — настройки Firebase для checklist.html
// Файл лежит в корне репозитория (рядом с checklist.html).
// Проект тот же, что у входа в личный кабинет (login.html): my-portfolio-analytics-d36ff.
// Так сессия входа действительна и для checklist.html.

import { initializeApp } from 'https://www.gstatic.com/firebasejs/10.8.0/firebase-app.js';
import { getAuth, onAuthStateChanged, signOut } from 'https://www.gstatic.com/firebasejs/10.8.0/firebase-auth.js';
import { getFirestore } from 'https://www.gstatic.com/firebasejs/10.8.0/firebase-firestore.js';

const firebaseConfig = {
            apiKey: 'AIzaSyDgr8mgQxBTTTGvmf70VkuEiELcNdiAR9U',
            authDomain: 'my-portfolio-analytics-d36ff.firebaseapp.com',
            projectId: 'my-portfolio-analytics-d36ff',
            storageBucket: 'my-portfolio-analytics-d36ff.firebasestorage.app',
            messagingSenderId: '321281212756',
            appId: '1:321281212756:web:87a10f3e5f352fcdf608c1'
        };

const app = initializeApp(firebaseConfig);

// Эти имена нужны checklist.html (строка 56)
export const auth = getAuth(app);
export const db = getFirestore(app);
export { onAuthStateChanged, signOut };
