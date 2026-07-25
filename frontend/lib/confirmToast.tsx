import { toast } from "react-hot-toast";

export const confirmAction = (
  message: string,
  onConfirm: () => void,
  onCancel?: () => void
) => {
  toast.custom(
    (t) => (
      <div
        className={`${
          t.visible ? "animate-enter" : "animate-leave"
        } max-w-md w-full bg-void-100/90 backdrop-blur border border-white/10 shadow-lg rounded-xl pointer-events-auto flex flex-col p-4 gap-4`}
      >
        <p className="text-slate-200 text-sm font-mono text-center">
          {message}
        </p>
        <div className="flex gap-3 justify-center">
          <button
            onClick={() => {
              toast.dismiss(t.id);
              onConfirm();
            }}
            className="px-4 py-2 bg-emerald-500/20 border border-emerald-500/40 text-emerald-400 rounded-lg text-xs font-mono hover:bg-emerald-500/30 transition-colors"
          >
            YES
          </button>
          <button
            onClick={() => {
              toast.dismiss(t.id);
              if (onCancel) onCancel();
            }}
            className="px-4 py-2 bg-red-500/20 border border-red-500/40 text-red-400 rounded-lg text-xs font-mono hover:bg-red-500/30 transition-colors"
          >
            NO
          </button>
        </div>
      </div>
    ),
    { duration: 5000 } // Keep it visible until action
  );
};
