'use client';

import { useState, useEffect } from 'react';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog';
import { Textarea } from '@/components/ui/textarea';
import { AlertCircle, CheckCircle, XCircle, Edit2, RefreshCw } from 'lucide-react';
import { api, PendingAction } from '@/lib/api';

interface ApprovalPanelProps {
  pendingActions: PendingAction[];
  onActionApproved: () => void;
}

export function ApprovalPanel({ pendingActions, onActionApproved }: ApprovalPanelProps) {
  const [loading, setLoading] = useState<Record<string, boolean>>({});
  const [editingActionId, setEditingActionId] = useState<string | null>(null);
  const [editPayload, setEditPayload] = useState<string>('');
  const [executionResults, setExecutionResults] = useState<Record<string, any>>({});
  const [previews, setPreviews] = useState<Record<string, any>>({});
  const [previewLoading, setPreviewLoading] = useState<string | null>(null);

  const handlePreview = async (action: PendingAction) => {
    const versionId = (action.payload as any)?.template_version_id;
    if (!versionId) return;
    setPreviewLoading(action.id);
    try {
      const templates = (await api.listOutreachTemplates()) as any[];
      let rendered: any = null;
      for (const t of templates) {
        const versions = (await api.listTemplateVersions(t.id)) as any[];
        const match = versions.find((v) => v.id === versionId);
        if (match) {
          rendered = await api.renderTemplateVersion(
            t.id,
            match.id,
            ((action.payload as any)?.variables || {}) as Record<string, unknown>,
          );
          break;
        }
      }
      if (rendered) {
        setPreviews((prev) => ({
          ...prev,
          [action.id]: {
            subject: rendered.subject ?? rendered.rendered_subject ?? '',
            body: rendered.body ?? rendered.rendered_body ?? rendered.content ?? '',
          },
        }));
      } else {
        setPreviews((prev) => ({
          ...prev,
          [action.id]: "Preview unavailable: template version not found among this company's templates.",
        }));
      }
    } catch (err) {
      setPreviews((prev) => ({
        ...prev,
        [action.id]: 'Preview unavailable: only approved template versions can be rendered.',
      }));
    } finally {
      setPreviewLoading(null);
    }
  };

  const handleApprove = async (actionId: string) => {
    setLoading((prev) => ({ ...prev, [actionId]: true }));
    try {
      const response = await api.approveAction(actionId);
      setExecutionResults((prev) => ({
        ...prev,
        [actionId]: response.execution,
      }));
      onActionApproved();
    } catch (err) {
      console.error('Failed to approve action:', err);
    } finally {
      setLoading((prev) => ({ ...prev, [actionId]: false }));
    }
  };

  const handleReject = async (actionId: string, reason: string) => {
    setLoading((prev) => ({ ...prev, [actionId]: true }));
    try {
      await api.rejectAction(actionId, reason || 'Rejected by user');
      onActionApproved();
    } catch (err) {
      console.error('Failed to reject action:', err);
    } finally {
      setLoading((prev) => ({ ...prev, [actionId]: false }));
    }
  };

  const handleEditAndReapprove = async (actionId: string) => {
    setLoading((prev) => ({ ...prev, [actionId]: true }));
    try {
      const edits = JSON.parse(editPayload);
      await api.editAndReapproveAction(actionId, edits);
      setEditingActionId(null);
      setEditPayload('');
      onActionApproved();
    } catch (err) {
      console.error('Failed to edit and reapprove action:', err);
    } finally {
      setLoading((prev) => ({ ...prev, [actionId]: false }));
    }
  };

  const getStatusIcon = (status: string) => {
    if (status === 'completed') return <CheckCircle className="h-4 w-4 text-green-600" />;
    if (status === 'failed') return <XCircle className="h-4 w-4 text-red-600" />;
    return <AlertCircle className="h-4 w-4 text-yellow-600" />;
  };

  return (
    <div className="w-80 flex flex-col gap-4 overflow-hidden">
      <Card className="p-4">
        <h3 className="font-semibold mb-2">Approval Queue</h3>
        <p className="text-xs text-gray-500">{pendingActions.length} pending</p>
      </Card>

      <div className="flex-1 overflow-y-auto space-y-3">
        {pendingActions.length === 0 ? (
          <Card className="p-4 text-center text-sm text-gray-500">
            No pending actions
          </Card>
        ) : (
          pendingActions.map((action) => (
            <Card key={action.id} className="p-4">
              <div className="flex items-start justify-between mb-2">
                <div className="flex-1">
                  <div className="flex items-center gap-2 mb-1">
                    {getStatusIcon(action.status)}
                    <Badge variant="outline" className="text-xs">
                      {action.action_type}
                    </Badge>
                  </div>
                  <p className="text-xs text-gray-500">
                    {new Date(action.created_at).toLocaleString()}
                  </p>
                </div>
              </div>

              {/* Payload Summary */}
              <div className="bg-gray-50 rounded p-2 my-2 max-h-24 overflow-y-auto">
                <pre className="text-xs whitespace-pre-wrap break-words">
                  {JSON.stringify(action.payload, null, 2)}
                </pre>
              </div>

              {/* Execution Result */}
              {executionResults[action.id] && (
                <div className={executionResults[action.id].status === 'completed' ? 'bg-green-50 border-green-200 rounded p-2 my-2 border' : 'bg-red-50 border-red-200 rounded p-2 my-2 border'}>
                  <p className="text-xs font-semibold">
                    Execution: {executionResults[action.id].status}
                  </p>
                  {executionResults[action.id].result?.reason && (
                    <p className="text-xs mt-1">{executionResults[action.id].result.reason}</p>
                  )}
                </div>
              )}

              {previews[action.id] && (
                <div className="rounded p-2 my-2 border bg-gray-50">
                  {typeof previews[action.id] === 'string' ? (
                    <p className="text-xs text-red-700">{previews[action.id]}</p>
                  ) : (
                    <>
                      <p className="text-xs font-semibold">{previews[action.id].subject}</p>
                      <p className="text-xs mt-1 whitespace-pre-wrap">{previews[action.id].body}</p>
                      <p className="text-[10px] mt-1 text-gray-500">
                        The AI-assistant disclosure is appended when the message is sent.
                      </p>
                    </>
                  )}
                </div>
              )}

              {/* Action Buttons */}
              <div className="flex gap-2 flex-wrap">
                {action.action_type === 'outreach' && (action.payload as any)?.template_version_id && (
                  <Button
                    size="sm"
                    variant="outline"
                    className="text-xs flex-1"
                    onClick={() => handlePreview(action)}
                    disabled={previewLoading === action.id}
                  >
                    {previewLoading === action.id ? 'Loading...' : 'Preview'}
                  </Button>
                )}
                <Button
                  size="sm"
                  onClick={() => handleApprove(action.id)}
                  disabled={loading[action.id]}
                  className="text-xs flex-1"
                >
                  {loading[action.id] ? (
                    <>
                      <RefreshCw className="h-3 w-3 mr-1 animate-spin" />
                      Approving...
                    </>
                  ) : (
                    'Approve'
                  )}
                </Button>

                <Dialog open={editingActionId === action.id} onOpenChange={(open) => {
                  if (!open) setEditingActionId(null);
                  else {
                    setEditingActionId(action.id);
                    setEditPayload(JSON.stringify(action.payload, null, 2));
                  }
                }}>
                  <DialogTrigger asChild>
                    <Button size="sm" variant="outline" className="text-xs flex-1">
                      <Edit2 className="h-3 w-3 mr-1" />
                      Edit
                    </Button>
                  </DialogTrigger>
                  <DialogContent>
                    <DialogHeader>
                      <DialogTitle>Edit Action</DialogTitle>
                      <DialogDescription>
                        Modify the payload and save to re-approve the action.
                      </DialogDescription>
                    </DialogHeader>
                    <div className="space-y-4">
                      <Textarea
                        value={editPayload}
                        onChange={(e) => setEditPayload(e.target.value)}
                        className="font-mono text-xs h-64"
                        placeholder="Enter valid JSON"
                      />
                      <div className="flex gap-2">
                        <Button
                          onClick={() => handleEditAndReapprove(action.id)}
                          disabled={loading[action.id]}
                          className="flex-1"
                        >
                          Save Edit & Reapprove
                        </Button>
                        <Button
                          variant="outline"
                          onClick={() => setEditingActionId(null)}
                          className="flex-1"
                        >
                          Cancel
                        </Button>
                      </div>
                    </div>
                  </DialogContent>
                </Dialog>

                <Dialog>
                  <DialogTrigger asChild>
                    <Button
                      size="sm"
                      variant="destructive"
                      className="text-xs flex-1"
                    >
                      Reject
                    </Button>
                  </DialogTrigger>
                  <DialogContent>
                    <DialogHeader>
                      <DialogTitle>Reject Action</DialogTitle>
                      <DialogDescription>
                        Provide a reason for rejecting this action.
                      </DialogDescription>
                    </DialogHeader>
                    <div className="space-y-4">
                      <Textarea
                        placeholder="Reason for rejection..."
                        onChange={(e) => {
                          const value = e.currentTarget.value;
                          e.currentTarget.dataset.reason = value;
                        }}
                      />
                      <div className="flex gap-2">
                        <Button
                          variant="destructive"
                          onClick={(e) => {
                            const reason = (e.currentTarget.previousElementSibling as HTMLElement)
                              ?.querySelector('textarea')?.value || '';
                            handleReject(action.id, reason);
                            (e.currentTarget.closest('[role="dialog"]') as HTMLElement)?.parentElement?.click?.();
                          }}
                          disabled={loading[action.id]}
                          className="flex-1"
                        >
                          Reject
                        </Button>
                        <Button variant="outline" className="flex-1">
                          Cancel
                        </Button>
                      </div>
                    </div>
                  </DialogContent>
                </Dialog>
              </div>
            </Card>
          ))
        )}
      </div>
    </div>
  );
}
