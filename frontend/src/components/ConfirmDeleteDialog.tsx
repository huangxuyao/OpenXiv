import { useI18n } from "../i18n";
import Dialog from "./Dialog";

interface Props {
  title: string;
  message: string;
  onCancel: () => void;
  onDelete: () => void;
}

export default function ConfirmDeleteDialog({ title, message, onCancel, onDelete }: Props) {
  const { t } = useI18n();
  return <Dialog title={title} onClose={onCancel} footer={<>
    <button type="button" className="btn" autoFocus onClick={onCancel}>{t("library.cancel")}</button>
    <button type="button" className="btn ps-danger" onClick={onDelete}>{t("library.delete")}</button>
  </>}>
    <p>{message}</p>
  </Dialog>;
}
