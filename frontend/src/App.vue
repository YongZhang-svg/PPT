<template>
  <div id="app">
    <HomeCardContainer />
  </div>
</template>

<script setup lang="ts">

import HomeCardContainer from '@/views/HomeCardContainer.vue'

</script>

<style>
* {
  margin: 0;
  padding: 0;
  box-sizing: border-box;
}

#app {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
  height: 100vh;
  width: 100vw;
  overflow: hidden;
}

.model-select-popper {
  min-width: 230px !important;
  width: auto !important;
}
</style>
