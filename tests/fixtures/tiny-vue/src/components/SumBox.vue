<template>
  <div class="sum-box">
    <input v-model="list" placeholder="1,2,3" />
    <!-- import Fake from 'not-a-package' -->
    <output>{{ total }}</output>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { sum } from '../calc.js'

const list = ref('1,2,3')
const total = computed(() => {
  try {
    return sum(list.value)
  } catch (e) {
    return e.message
  }
})
</script>

<style scoped>
.sum-box { display: flex; gap: 0.5em; }
</style>
