<template>
  <div class="video-player-component">
    <video
      ref="videoRef"
      class="player"
      :src="src"
      controls
      @play="onPlay"
      @pause="onPause"
      @loadedmetadata="onLoaded"
    />
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'

const props = defineProps<{ src: string }>()
const emit = defineEmits<{
  play: []
  pause: []
  loaded: [duration: number]
}>()

const videoRef = ref<HTMLVideoElement>()

function onPlay() { emit('play') }
function onPause() { emit('pause') }
function onLoaded() {
  if (videoRef.value) emit('loaded', videoRef.value.duration)
}

defineExpose({
  play: () => videoRef.value?.play(),
  pause: () => videoRef.value?.pause(),
  seek: (t: number) => { if (videoRef.value) videoRef.value.currentTime = t },
  getDuration: () => videoRef.value?.duration || 0
})
</script>

<style scoped>
.player {
  width: 100%;
  height: 100%;
  object-fit: contain;
}
</style>
