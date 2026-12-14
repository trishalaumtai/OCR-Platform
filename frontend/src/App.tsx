import { LoaderCircle } from 'lucide-react'
import { createBrowserRouter, Navigate, RouterProvider } from 'react-router'
import { AppShell } from './components/layout/AppShell'
import { useAuth } from './context/authContext'
import { AuthProvider } from './context/AuthProvider'
import { OcrSessionProvider } from './context/OcrSessionProvider'
import { SignInPage } from './pages/SignInPage'
import { BatchPage } from './pages/BatchPage'
import { DocumentsPage } from './pages/DocumentsPage'
import { PrivacyPage } from './pages/PrivacyPage'
import { UploadPage } from './pages/UploadPage'

const router = createBrowserRouter([
  {
    path: '/',
    element: <AppShell />,
    // Shown only while the first lazily loaded page (e.g. /review opened directly) downloads.
    hydrateFallbackElement: <PageLoading />,
    children: [
      { index: true, element: <Navigate to="/upload" replace /> },
      { path: 'upload', element: <UploadPage /> },
      // The review workspace (viewer, editor, export) is a separate file, downloaded when first
      // opened, so the upload page loads faster.
      {
        path: 'review/:jobId?',
        lazy: async () => ({ Component: (await import('./pages/ReviewPage')).ReviewPage }),
      },
      { path: 'documents', element: <DocumentsPage /> },
      // Comparing two documents: its own file too, downloaded when first opened.
      {
        path: 'compare',
        lazy: async () => ({ Component: (await import('./pages/ComparePage')).ComparePage }),
      },
      { path: 'batches/:batchId', element: <BatchPage /> },
      { path: 'privacy', element: <PrivacyPage /> },
      { path: '*', element: <Navigate to="/upload" replace /> },
    ],
  },
])

export default function App() {
  return (
    <AuthProvider>
      <SignedInOnly />
    </AuthProvider>
  )
}

/**
 * Nothing but the sign-in page until there is a session. The document session is keyed by the
 * user, so signing out (or signing in as someone else) starts from a clean slate; the address bar
 * keeps the page, so signing in again after an expired session returns to it.
 */
function SignedInOnly() {
  const { status, user } = useAuth()
  if (status !== 'signedIn' || !user) return <SignInPage />
  return (
    <OcrSessionProvider key={user.username}>
      <RouterProvider router={router} />
    </OcrSessionProvider>
  )
}

function PageLoading() {
  return (
    <div className="flex h-full items-center justify-center p-16" role="status">
      <LoaderCircle className="text-brand-500 size-8 animate-spin" aria-hidden />
    </div>
  )
}
