import { FileUp, Loader2 } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { toast } from 'sonner'

import { useImportLeads } from '@/api/leads'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ApiError, errorMessage } from '@/lib/api/client'
import type { ImportReport } from '@/lib/api/types'
import { formatNumber } from '@/lib/format'

const REQUIRED = ['first_name', 'last_name', 'email', 'job_title', 'company_name', 'company_domain']
const OPTIONAL = [
  'department', 'seniority', 'linkedin_url', 'source', 'notes', 'owner_email',
  'industry', 'employee_count', 'country', 'revenue_range', 'company_description',
]

function fileLevelDetails(error: unknown): string | null {
  if (!(error instanceof ApiError) || !error.details || typeof error.details !== 'object') return null
  const details = error.details as { missing_columns?: string[]; columns?: string[] }
  if (details.missing_columns) return `Missing columns: ${details.missing_columns.join(', ')}`
  if (details.columns) return `Duplicate columns: ${details.columns.join(', ')}`
  return null
}

function ReportView({ report }: { report: ImportReport }) {
  const invalid = report.invalid_rows.length
  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-3 gap-3 text-sm">
        <div className="rounded-md border p-3">
          <p className="text-xs text-muted-foreground">Rows</p>
          <p className="text-lg font-semibold tabular-nums">{formatNumber(report.total_rows)}</p>
        </div>
        <div className="rounded-md border p-3">
          <p className="text-xs text-muted-foreground">{report.dry_run ? 'Valid' : 'Imported'}</p>
          <p className="text-lg font-semibold tabular-nums">
            {formatNumber(report.dry_run ? report.total_rows - invalid : report.imported)}
          </p>
        </div>
        <div className="rounded-md border p-3">
          <p className="text-xs text-muted-foreground">Invalid</p>
          <p className="text-lg font-semibold text-destructive tabular-nums">{formatNumber(invalid)}</p>
        </div>
      </div>
      {!report.dry_run && (
        <p className="text-sm text-muted-foreground">
          {report.companies_created} new compan{report.companies_created === 1 ? 'y' : 'ies'} created,{' '}
          {report.companies_matched} matched to existing records.
        </p>
      )}
      {report.ignored_columns.length > 0 && (
        <p className="text-sm text-muted-foreground">Ignored columns: {report.ignored_columns.join(', ')}</p>
      )}
      {invalid > 0 && (
        <div className="max-h-56 overflow-y-auto rounded-md border">
          <table className="w-full text-sm">
            <caption className="sr-only">Invalid rows</caption>
            <thead className="sticky top-0 bg-muted text-left text-xs">
              <tr>
                <th className="px-3 py-2 font-medium">Line</th>
                <th className="px-3 py-2 font-medium">Problem</th>
              </tr>
            </thead>
            <tbody>
              {report.invalid_rows.map((row) => (
                <tr key={row.row} className="border-t align-top">
                  <td className="px-3 py-1.5 tabular-nums">{row.row}</td>
                  <td className="px-3 py-1.5">
                    {row.errors.map((error, index) => (
                      <p key={index}>
                        {error.field && <span className="font-medium">{error.field}: </span>}
                        {error.message}
                      </p>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {report.warnings.length > 0 && (
        <ul className="list-disc pl-5 text-sm text-muted-foreground">
          {report.warnings.map((warning, index) => (
            <li key={index}>
              Line {warning.row}, {warning.field}: {warning.message}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/**
 * CSV import with a validation pass first: the user sees every invalid row before
 * anything is written, then imports the valid rows (or fixes the file and retries).
 */
export function ImportLeadsDialog({ trigger }: { trigger: ReactNode }) {
  const [open, setOpen] = useState(false)
  const [file, setFile] = useState<File | null>(null)
  const mutation = useImportLeads()
  const report = mutation.data

  function onOpenChange(next: boolean) {
    if (next) {
      setFile(null)
      mutation.reset()
    }
    setOpen(next)
  }

  async function run(dryRun: boolean) {
    if (!file) return
    try {
      const result = await mutation.mutateAsync({ file, dryRun })
      if (!dryRun) toast.success(`Imported ${result.imported} lead${result.imported === 1 ? '' : 's'}`)
    } catch {
      // Shown inline below.
    }
  }

  const validated = report?.dry_run === true
  const imported = report?.dry_run === false
  const validRows = report ? report.total_rows - report.invalid_rows.length : 0

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogTrigger asChild>{trigger}</DialogTrigger>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Import leads from CSV</DialogTitle>
          <DialogDescription>
            The file is validated first. Invalid rows are listed with their line number and are never imported.
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-4">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="import-file">CSV file (max 2 MB, 5,000 rows)</Label>
            <Input
              id="import-file"
              type="file"
              accept=".csv,text/csv"
              disabled={imported}
              onChange={(event) => {
                setFile(event.target.files?.[0] ?? null)
                mutation.reset()
              }}
            />
          </div>
          <details className="text-sm text-muted-foreground">
            <summary className="cursor-pointer">Expected columns</summary>
            <p className="mt-2">
              Required: <code className="font-mono text-xs">{REQUIRED.join(', ')}</code>
            </p>
            <p className="mt-1">
              Optional: <code className="font-mono text-xs">{OPTIONAL.join(', ')}</code>
            </p>
          </details>
          {mutation.isError && (
            <Alert variant="destructive">
              <AlertTitle>{errorMessage(mutation.error)}</AlertTitle>
              {fileLevelDetails(mutation.error) && <AlertDescription>{fileLevelDetails(mutation.error)}</AlertDescription>}
            </Alert>
          )}
          {report && <ReportView report={report} />}
        </div>
        <DialogFooter>
          {imported ? (
            <Button onClick={() => setOpen(false)}>Done</Button>
          ) : validated ? (
            <>
              <Button variant="outline" onClick={() => setOpen(false)}>
                Cancel
              </Button>
              <Button disabled={validRows === 0 || mutation.isPending} onClick={() => void run(false)}>
                {mutation.isPending && <Loader2 className="animate-spin" aria-hidden />}
                Import {formatNumber(validRows)} valid row{validRows === 1 ? '' : 's'}
              </Button>
            </>
          ) : (
            <Button disabled={!file || mutation.isPending} onClick={() => void run(true)}>
              {mutation.isPending ? <Loader2 className="animate-spin" aria-hidden /> : <FileUp aria-hidden />}
              Validate file
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
