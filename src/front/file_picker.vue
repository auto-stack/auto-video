<!-- Web-only File API and picture detection, scoped to the adjacent controlled video. -->
<script setup lang="ts">
import { ref, watch, onMounted, onBeforeUnmount } from 'vue'

const props = defineProps<{ trigger: number; source: string }>()
const emit = defineEmits<{ ready: []; pick: [string, string]; missing: [boolean] }>()
const input = ref<HTMLInputElement | null>(null)
let video: HTMLVideoElement | null = null
let localUrl = ''
let missing = false

// A browser can play just the audio stream without firing a media error.
// Wait for playback, and retract the notice if dimensions arrive later.
function checkPicture() {
  if (!video || video.readyState < 2 || video.currentTime < 0.5 || video.error) return
  const next = !video.videoWidth || !video.videoHeight
  if (next !== missing) {
    missing = next
    emit('missing', next)
  }
}

onMounted(() => {
  video = input.value?.parentElement?.querySelector('video') ?? null
  video?.addEventListener('timeupdate', checkPicture)
  video?.addEventListener('resize', checkPicture)
  emit('ready')
})

function release() {
  if (localUrl) URL.revokeObjectURL(localUrl)
  localUrl = ''
}

onBeforeUnmount(() => {
  video?.removeEventListener('timeupdate', checkPicture)
  video?.removeEventListener('resize', checkPicture)
  release()
})

watch(() => props.source, (source) => {
  missing = false
  if (source !== localUrl) release()
}, { flush: 'post' })

watch(() => props.trigger, () => input.value?.click())

function onChange(e: Event) {
  const el = e.target as HTMLInputElement
  const file = el.files?.[0]
  if (file) {
    release()
    localUrl = URL.createObjectURL(file)
    emit('pick', localUrl, file.name)
  }
  el.value = ''
}
</script>

<template>
  <input ref="input" type="file" accept="video/*,.mp4,.m4v,.webm,.mkv,.mov,.avi,.ts,.m2ts,.flv,.wmv,.mpg,.mpeg"
    style="display: none" @change="onChange" />
</template>
