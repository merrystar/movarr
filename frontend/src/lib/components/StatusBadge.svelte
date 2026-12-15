<script lang="ts">
  import * as m from '../../paraglide/messages';

  interface Props {
    connected: boolean;
    connectedLabel?: string;
    disconnectedLabel?: string;
  }

  let {
    connected,
    connectedLabel = '',
    disconnectedLabel = '',
  }: Props = $props();
</script>

<span
  class={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
    connected ? 'bg-success-soft text-success-ink' : 'bg-danger-soft text-danger-ink'
  }`}
>
  {connected ? (connectedLabel || m.badge_connected()) : (disconnectedLabel || m.badge_disconnected())}
</span>
