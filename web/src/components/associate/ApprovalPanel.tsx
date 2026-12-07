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
      await api.editAndReapproveAction(actionId, { payload: edits });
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
                <div className={`bg-${executionResults[action.id].status === 'completed' ? 'green' : 'red'}-50 rounded p-2 my-2 border border-${executionResults[action.id].status === 'completed' ? 'green' : 'red'}-200`}>
                  <p className="text-xs font-semibold">
                    Execution: {executionResults[action.id].status}
                  </p>
                  {executionResults[action.id].result?.reason && (
                    <p className="text-xs mt-1">{executionResults[action.id].result.reason}</p>
                  )}
                </div>
              )}

              {/* Action Buttons */}
              <div className="flex gap-2 flex-wrap">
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
