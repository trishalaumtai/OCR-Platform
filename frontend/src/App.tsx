import { createBrowserRouter, Navigate, RouterProvider } from 'react-router'
import { AppShell } from './components/layout/AppShell'
import { OcrSessionProvider } from './context/OcrSessionProvider'
import { ReviewPage } from './pages/ReviewPage'
import { UploadPage } from './pages/UploadPage'

const router = createBrowserRouter([
  {
    path: '/',
    element: <AppShell />,
    children: [
      { index: true, element: <Navigate to="/upload" replace /> },
      { path: 'upload', element: <UploadPage /> },
      { path: 'review', element: <ReviewPage /> },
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
