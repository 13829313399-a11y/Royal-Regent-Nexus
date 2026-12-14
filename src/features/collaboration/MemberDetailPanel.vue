<script setup lang="ts">
import { ref, watch } from 'vue'
import { Building2, MessagesSquare, X, BriefcaseBusiness } from '@lucide/vue'
import AvatarPreviewDialog from '@/components/directory/AvatarPreviewDialog.vue'
import { directoryDepartmentLabel, directoryFactoryLabel } from '@/lib/directoryLabels'
import type { DirectoryMember } from '@/api/directory'
import MemberIdentity from './MemberIdentity.vue'

const props = defineProps<{ member: DirectoryMember; canChat?: boolean; closable?: boolean }>()
defineEmits<{ close: []; chat: [DirectoryMember] }>()
const preview = ref(false)
watch(
  () => props.member.id,
  () => {
    preview.value = false
  },
)
const presenceNames = { online: '在线', away: '最近在线', offline: '离线' }
</script>
<template>
  <section class="connect-profile" aria-label="成员工作档案">
    <header>
      <h3>组织档案</h3>
      <button v-if="closable" class="connect-icon-button" aria-label="关闭成员档案" @click="$emit('close')">
        <X :size="17" />
      </button>
    </header>
    <div class="connect-profile-person">
      <button
        class="connect-avatar-button"
        :aria-label="'预览' + member.display_name + '的头像'"
        @click="preview = true"
      >
        <MemberIdentity
          large
          :name="member.display_name"
          :avatar="member.avatar_url"
          :presence="member.presence_state"
        />
      </button>
      <h2>{{ member.display_name }}</h2>
      <span class="connect-presence-text" :data-presence="member.presence_state">
        {{ presenceNames[member.presence_state] }}
      </span>
    </div>
    <div class="connect-assignment">
      <h4>
        <Building2 :size="15" />
        主任职
      </h4>
      <strong>{{ member.position }}</strong>
      <p>
        {{ member.org_name || directoryFactoryLabel(member.primary_factory_id) }} ·
        {{ directoryDepartmentLabel(member.primary_department) }}
      </p>
    </div>
    <div v-if="member.additional_assignments?.length" class="connect-assignment">
      <h4>
        <BriefcaseBusiness :size="15" />
        兼职任职
      </h4>
      <div v-for="(job, index) in member.additional_assignments" :key="index">
        <strong>{{ job.position }}</strong>
        <p>{{ job.org_name }} · {{ directoryDepartmentLabel(job.department) }}</p>
      </div>
    </div>
    <button v-if="canChat" class="connect-primary" @click="$emit('chat', member)">
      <MessagesSquare :size="16" />
      发私信
    </button>
    <AvatarPreviewDialog v-if="preview" :member="member" @close="preview = false" />
  </section>
</template>
