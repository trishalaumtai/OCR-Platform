import { LoaderCircle } from 'lucide-react'
import { createBrowserRouter, Navigate, RouterProvider } from 'react-router'
import { AppShell } from './components/layout/AppShell'
import { OcrSessionProvider } from './context/OcrSessionProvider'
import { DocumentsPage } from './pages/DocumentsPage'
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
      { path: '*', element: <Navigate to="/upload" replace /> },
    ],
  },
])

export default function App() {
  return (
    <OcrSessionProvider>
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
