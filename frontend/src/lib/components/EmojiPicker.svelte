<script lang="ts">
  import { Smile } from 'lucide-svelte';
  import * as m from '../../paraglide/messages';
  import { getLocale } from '../../paraglide/runtime';
  import DropdownMenu from './DropdownMenu.svelte';

  interface Props {
    value: string;
  }

  let { value = $bindable('') }: Props = $props();

  const KO_I18N = {
    categoriesLabel: '카테고리',
    emojiUnsupportedMessage: '브라우저가 컬러 이모지를 지원하지 않습니다.',
    favoritesLabel: '최근 사용',
    loadingMessage: '불러오는 중…',
    networkErrorMessage: '이모지를 불러오지 못했습니다.',
    regionLabel: '이모지 선택기',
    searchDescription: '검색 결과가 있으면 위/아래 키로 이동하고 Enter로 선택하세요.',
    searchLabel: '검색',
    searchResultsLabel: '검색 결과',
    skinToneDescription: '피부색 선택',
    skinToneLabel: '피부색 선택 ({skinTone})',
    skinTonesLabel: '피부색',
    skinTones: ['기본', '밝은 톤', '중간 밝은 톤', '중간 톤', '중간 어두운 톤', '어두운 톤'],
    categories: {
      custom: '사용자 지정',
      'smileys-emotion': '표정 및 감정',
      'people-body': '사람 및 신체',
      'animals-nature': '동물 및 자연',
      'food-drink': '음식 및 음료',
      'travel-places': '여행 및 장소',
      activities: '활동',
      objects: '사물',
      symbols: '기호',
      flags: '깃발',
    },
  };

  let open = $state(false);
  let ready = $state(false);
  let isDark = $state(false);
  let containerEl: HTMLDivElement | undefined = $state();
  let triggerEl: HTMLButtonElement | undefined = $state();
  let pickerHostEl: HTMLDivElement | undefined = $state();

  async function ensurePickerLoaded() {
    if (!ready) {
      await import('emoji-picker-element');
      ready = true;
    }
  }

  function toggleOpen() {
    open = !open;
    if (open) {
      isDark = document.documentElement.classList.contains('dark');
      void ensurePickerLoaded();
    }
  }

  function mountPicker(node: HTMLDivElement) {
    const picker = document.createElement('emoji-picker');
    const lang = getLocale();
    picker.className = isDark ? 'dark' : 'light';
    picker.locale = lang;
    (picker as unknown as { emojiVersion: number }).emojiVersion = 15.1;
    if (lang === 'ko') {
      picker.dataSource = 'https://cdn.jsdelivr.net/npm/emoji-picker-element-data@^1/ko/cldr/data.json';
      picker.i18n = KO_I18N;
    }
    picker.style.width = '100%';
    picker.style.height = '350px';
    picker.style.setProperty('--background', 'var(--app-surface)');
    picker.style.setProperty('--border-color', 'var(--app-border-subtle)');
    picker.style.setProperty('--border-size', '0px');
    picker.style.setProperty('--input-border-color', 'var(--app-border)');
    picker.style.setProperty('--input-border-radius', '0.5rem');
    picker.style.setProperty('--input-border-size', '1px');
    picker.style.setProperty('--input-padding', '0 0.625rem');
    picker.style.setProperty('--input-font-size', '0.75rem');
    picker.style.setProperty('--input-line-height', '2rem');
    picker.style.setProperty('--input-font-color', 'var(--app-ink)');
    picker.style.setProperty('--input-placeholder-color', 'var(--app-ink-muted)');
    picker.style.setProperty('--text-color', 'var(--app-ink)');
    picker.style.setProperty('--category-font-color', 'var(--app-ink-muted)');
    picker.style.setProperty('--button-hover-background', 'var(--app-surface-hover)');
    picker.style.setProperty('--button-active-background', 'var(--app-accent-soft)');
    picker.style.setProperty('--indicator-color', 'var(--app-accent)');
    picker.style.setProperty('--outline-color', 'var(--app-accent)');
    picker.style.setProperty('--emoji-size', '1.3rem');
    picker.style.setProperty('--category-emoji-size', '1.05rem');
    picker.style.setProperty('--category-emoji-padding', '0.2rem');
    picker.style.setProperty('--num-columns', '8');

    const onEmojiClick = (ev: Event) => {
      const detail = (ev as CustomEvent<{ unicode?: string }>).detail;
      if (detail?.unicode) {
        value = detail.unicode;
        open = false;
      }
    };
    picker.addEventListener('emoji-click', onEmojiClick);
    node.appendChild(picker);

    // Inject Shadow DOM tweaks: keep category nav inside width and show a visible label above Recent emojis
    const recentLabel = m.cat_emoji_recent().replace(/["\\]/g, '');
    queueMicrotask(() => {
      if (!picker.shadowRoot) return;
      const style = document.createElement('style');
      style.textContent = `
        .pad-top {
          display: none;
        }
        .search-row {
          padding: 8px 8px 6px;
        }
        .search {
          height: 34px;
          background: var(--app-surface-subtle);
          transition: border-color 150ms ease;
          box-sizing: border-box;
        }
        .search:focus {
          border-color: var(--app-accent);
          outline: none;
        }
        .skintone-list {
          right: 8px;
          inset-inline-end: 8px;
          top: 8px;
          z-index: 5;
          transition: none !important;
          padding: 4px 6px;
          border: 1px solid var(--app-border-subtle);
          border-radius: 8px;
          box-shadow: 0 6px 16px rgba(0, 0, 0, 0.14);
        }
        .nav {
          padding: 0 0 4px 0;
          overflow: hidden;
        }
        .nav-button {
          min-width: 0;
          padding: 0;
        }
        .favorites {
          display: grid;
          grid-template-columns: repeat(var(--num-columns, 8), var(--total-emoji-size));
          justify-content: space-around;
          align-items: center;
          overflow-x: hidden;
          overflow-y: hidden;
          padding: 6px 0;
          border-top: 1px solid var(--app-border-subtle);
        }
        .favorites::before {
          content: "${recentLabel}";
          grid-column: 1 / -1;
          font-size: 11px;
          font-weight: 600;
          color: var(--app-ink-muted);
          margin-bottom: 4px;
          padding: 0 10px;
        }
      `;
      picker.shadowRoot.appendChild(style);
    });

    return {
      destroy() {
        picker.removeEventListener('emoji-click', onEmojiClick);
        picker.remove();
      },
    };
  }
</script>

<div class="relative shrink-0" bind:this={containerEl}>
  <button
    bind:this={triggerEl}
    type="button"
    onclick={toggleOpen}
    data-tooltip={m.cat_emoji_pick()}
    aria-label={m.cat_emoji_pick()}
    aria-expanded={open}
    class="inline-flex h-[38px] w-[38px] items-center justify-center rounded-lg border border-line bg-surface-subtle text-base transition-colors hover:border-accent hover:bg-surface-hover focus:border-accent focus:outline-none"
  >
    {#if value}
      <span class="leading-none">{value}</span>
    {:else}
      <Smile class="h-4 w-4 text-ink-muted" />
    {/if}
  </button>

  <DropdownMenu
    {open}
    anchor={triggerEl}
    container={containerEl}
    minWidth={352}
    estimatedHeight={395}
    onclose={() => { open = false; }}
  >
    <div class="flex flex-col bg-surface">
      {#if value}
        <div class="flex items-center justify-between border-b border-line-subtle p-2 text-xs">
          <span class="flex items-center gap-1.5 pl-1 text-ink-secondary">
            <span class="text-base leading-none">{value}</span>
          </span>
          <button
            type="button"
            onclick={() => { value = ''; open = false; }}
            class="rounded-md border border-line bg-surface-muted px-2.5 py-1 text-[11px] font-medium text-ink-secondary hover:bg-surface-hover-strong"
          >
            {m.cat_emoji_clear()}
          </button>
        </div>
      {/if}
      {#if ready}
        <div bind:this={pickerHostEl} use:mountPicker class="w-full"></div>
      {:else}
        <div class="flex h-[350px] items-center justify-center text-xs text-ink-muted">...</div>
      {/if}
    </div>
  </DropdownMenu>
</div>
