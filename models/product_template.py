# -*- coding: utf-8 -*-

from odoo import models, fields, api
import xmlrpc.client
import base64

class ProductTemplate(models.Model):
    _inherit = 'product.template'
    old_id = fields.Integer(string="Antiguo id", copy=False, readonly=True)

    def get_products(self):
        """Obtener productos de Odoo 15 que no han sido creados en esta base de datos"""
        try:
            # Productos ya creados y obtenidos de la versión 15 
            products_already_created = self.env['product.template'].search([('old_id', '!=', False)]).mapped('old_id')
            
            # Obtener conexión
            company = self.env.company
            if not all([company.link, company.username, company.password, company.db]):
                raise models.ValidationError("Complete todos los datos de conexión: Link, Base de datos, Usuario y Contraseña")
            
            # Formatear URL
            link = company.link
            if not link.startswith(('http://', 'https://')):
                link = 'http://' + link
            
            # Autenticar
            common = xmlrpc.client.ServerProxy('{}/xmlrpc/2/common'.format(link))
            uid = common.authenticate(company.db, company.username, company.password, {})
            
            if not uid:
                raise models.ValidationError("Error de autenticación: Verifique usuario y contraseña")
            
            # Crear conexión a objetos
            models_proxy = xmlrpc.client.ServerProxy('{}/xmlrpc/2/object'.format(link))
            
            # Buscar productos que NO están en products_already_created
            domain = [('id', 'not in', products_already_created)] if products_already_created else []
            
            # Campos a obtener
            fields_to_get = [
                'id', 'name', 'purchase_ok', 'sale_ok', 'detailed_type', 
                'invoice_policy', 'uom_id', 'uom_po_id', 'list_price', 
                'taxes_id', 'standard_price', 'categ_id', 'default_code', 
                'barcode', 'description'
            ]
            
            products_v15 = models_proxy.execute_kw(
                company.db, uid, company.password,
                'product.template', 'search_read',
                [domain], 
                {'fields': fields_to_get}
            )
            
            created_count = 0
            error_count = 0
            print("products_v15 ", products_v15, "\n\n")

            # Pre-cache y creación de UOMs
            uom_cache = self._prepare_uoms_cache(products_v15, models_proxy, company, uid)
            
            # Pre-cache y creación de categorías
            categ_cache = self._prepare_categories_cache(products_v15, models_proxy, company, uid)

            for product_v15 in products_v15:
                print(f"Procesando producto: {product_v15['name']} \n (ID: {product_v15['id']})")
                
                # Obtener UOM ID del cache
                uom_po_id = False
                if product_v15.get('uom_po_id'):
                    uom_old_id = product_v15['uom_po_id'][0]
                    uom_po_id = uom_cache.get(uom_old_id, False)
                
                # Obtener categoría ID del cache
                categ_id = False
                if product_v15.get('categ_id'):
                    categ_old_id = product_v15['categ_id'][0]
                    categ_id = categ_cache.get(categ_old_id, False)
                
                # Preparar datos para crear el producto
                product_vals = {
                    'name': product_v15['name'],
                    'old_id': product_v15['id'],
                    'sale_ok': product_v15.get('sale_ok'),
                    'purchase_ok': product_v15.get('purchase_ok'),
                    'type': product_v15.get('detailed_type') if product_v15.get('detailed_type') != 'product' else 'consu',
                    'invoice_policy': product_v15.get('invoice_policy', 'order'),
                    'uom_id': uom_po_id or self.env.ref('uom.product_uom_unit').id,
                    'uom_po_id': uom_po_id or self.env.ref('uom.product_uom_unit').id,
                    'list_price': product_v15.get('list_price', 0.0),
                    'standard_price': product_v15.get('standard_price', 0.0),
                    'default_code': product_v15.get('default_code'),
                    'barcode': product_v15.get('barcode'),
                    'categ_id': categ_id,
                    'description': product_v15.get('description', ''),
                }

                # Añadir imagen si existe
                # if product_v15.get('image_1920'):
                #     try:
                #         # El campo image_1920 ya viene en base64 desde XML-RPC
                #         product_vals['image_1920'] = product_v15['image_1920']
                #         print(f"   📷 Imagen encontrada para {product_v15['name']}")
                #     except Exception as img_error:
                #         print(f"   ⚠️ Error procesando imagen: {str(img_error)}")
                
                try:
                    new_product = self.env['product.template'].create(product_vals)
                    created_count += 1
                    print(f"✅ Producto creado: {new_product.name} (ID: {new_product.id})")
                    
                    # Commit después de cada producto exitoso
                    self.env.cr.commit()
                    
                except Exception as create_error:
                    error_count += 1
                    print(f"❌ Error creando producto {product_v15['name']}: {str(create_error)}")
                    
                    # Intentar con valores mínimos si falla la creación completa
                    try:
                        minimal_vals = {
                            'name': product_v15['name'],
                            'old_id': product_v15['id'],
                            'type': 'consu',
                            'list_price': product_v15.get('list_price', 0.0),
                            'uom_id': self.env.ref('uom.product_uom_unit').id,
                            'uom_po_id': self.env.ref('uom.product_uom_unit').id,
                        }
                        new_product = self.env['product.template'].create(minimal_vals)
                        created_count += 1
                        print(f"✅ Producto creado (mínimo): {new_product.name}")
                        self.env.cr.commit()
                    except Exception as second_error:
                        print(f"❌ Error persistente creando producto {product_v15['name']}: {str(second_error)}")
                        continue

            # Resumen final
            summary = f"""
            📊 Resumen de importación:
            ✅ Productos creados exitosamente: {created_count}
            ❌ Errores: {error_count}
            📦 Total procesados: {len(products_v15)}
            """
            print(summary)
            
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': 'Importación Completada',
                    'message': f'Se importaron {created_count} productos. Errores: {error_count}',
                    'type': 'success' if error_count == 0 else 'warning',
                    'sticky': True,
                }
            }
            
        except xmlrpc.client.ProtocolError as e:
            raise models.ValidationError(f"Error de conexión: {e.errmsg}")
        except xmlrpc.client.Fault as e:
            raise models.ValidationError(f"Error del servidor Odoo 15: {e.faultString}")
        except Exception as e:
            raise models.ValidationError(f"Error al obtener productos: {str(e)}")

    def _prepare_uoms_cache(self, products_v15, models_proxy, company, uid):
        """Preparar cache de UOMs, creando las que no existan"""
        uom_cache = {}
        
        # Obtener UOMs únicas de los productos
        uom_old_ids = set()
        for product in products_v15:
            if product.get('uom_id'):
                uom_old_ids.add(product['uom_id'][0])
            if product.get('uom_po_id'):
                uom_old_ids.add(product['uom_po_id'][0])
        
        if not uom_old_ids:
            return uom_cache
        
        # Obtener información de UOMs desde Odoo 15
        uoms_v15 = models_proxy.execute_kw(
            company.db, uid, company.password,
            'uom.uom', 'search_read',
            [[('id', 'in', list(uom_old_ids))]], 
            {'fields': ['id', 'name', 'category_id', 'uom_type', 'factor', 'rounding']}
        )
        
        for uom_v15 in uoms_v15:
            # Buscar si ya existe
            existing_uom = self.env['uom.uom'].search([
                ('name', '=', uom_v15['name'])
            ], limit=1)
            
            if existing_uom:
                uom_cache[uom_v15['id']] = existing_uom.id
                print(f"✅ UOM encontrada: {uom_v15['name']}")
            else:
                # Crear UOM si no existe
                try:
                    # Buscar o crear categoría de UOM
                    uom_category = self.env['uom.category'].search([
                        ('name', '=', uom_v15['category_id'][1])
                    ], limit=1)
                    
                    if not uom_category:
                        uom_category = self.env['uom.category'].create({
                            'name': uom_v15['category_id'][1]
                        })
                    
                    new_uom = self.env['uom.uom'].create({
                        'name': uom_v15['name'],
                        'category_id': uom_category.id,
                        'uom_type': uom_v15['uom_type'],
                        'factor': uom_v15['factor'],
                        'rounding': uom_v15['rounding'],
                        'old_id': uom_v15['id'],
                    })
                    uom_cache[uom_v15['id']] = new_uom.id
                    print(f"✅ UOM creada: {uom_v15['name']}")
                    
                except Exception as e:
                    print(f"❌ Error creando UOM {uom_v15['name']}: {str(e)}")
                    # Usar UOM por defecto
                    uom_cache[uom_v15['id']] = self.env.ref('uom.product_uom_unit').id
        
        return uom_cache

    def _prepare_categories_cache(self, products_v15, models_proxy, company, uid):
        """Preparar cache de categorías, creando las que no existan"""
        categ_cache = {}
        
        # Obtener categorías únicas de los productos
        categ_old_ids = set()
        for product in products_v15:
            if product.get('categ_id'):
                categ_old_ids.add(product['categ_id'][0])
        
        if not categ_old_ids:
            return categ_cache
        
        # Obtener información de categorías desde Odoo 15
        categories_v15 = models_proxy.execute_kw(
            company.db, uid, company.password,
            'product.category', 'search_read',
            [[('id', 'in', list(categ_old_ids))]], 
            {'fields': ['id', 'name', 'parent_id']}
        )
        
        # Primero procesar categorías sin padre, luego las que tienen
        categories_v15.sort(key=lambda x: 0 if not x.get('parent_id') else 1)
        
        for categ_v15 in categories_v15:
            # Buscar si ya existe
            existing_categ = self.env['product.category'].search([
                ('old_id', '=', categ_v15['id'])
            ], limit=1)
            
            if existing_categ:
                categ_cache[categ_v15['id']] = existing_categ.id
                print(f"✅ Categoría encontrada: {categ_v15['name']}")
            else:
                # Crear categoría si no existe
                try:
                    parent_id = False
                    if categ_v15.get('parent_id'):
                        # Buscar padre en el cache
                        parent_id = categ_cache.get(categ_v15['parent_id'][0], False)
                    
                    new_categ = self.env['product.category'].create({
                        'name': categ_v15['name'],
                        'parent_id': parent_id,
                        'old_id': categ_v15['id'],
                    })
                    categ_cache[categ_v15['id']] = new_categ.id
                    print(f"✅ Categoría creada: {categ_v15['name']}")
                    
                except Exception as e:
                    print(f"❌ Error creando categoría {categ_v15['name']}: {str(e)}")
                    # Usar categoría por defecto
                    default_categ = self.env.ref('product.product_category_all')
                    categ_cache[categ_v15['id']] = default_categ.id
        
        return categ_cache
    

    def update_products_spanish_names(self):
        """Actualizar nombres y datos en español para productos ya migrados"""
        try:
            # Productos que ya fueron migrados (tienen old_id)
            migrated_products = self.env['product.template'].search([('old_id', '!=', False)])
            
            if not migrated_products:
                raise models.ValidationError("No hay productos migrados para actualizar")
            
            print(f"🔄 Iniciando actualización de {len(migrated_products)} productos...")
            
            # Obtener conexión
            company = self.env.company
            if not all([company.link, company.username, company.password, company.db]):
                raise models.ValidationError("Complete todos los datos de conexión: Link, Base de datos, Usuario y Contraseña")
            
            # Formatear URL
            link = company.link
            if not link.startswith(('http://', 'https://')):
                link = 'http://' + link
            
            # Autenticar
            common = xmlrpc.client.ServerProxy('{}/xmlrpc/2/common'.format(link))
            uid = common.authenticate(company.db, company.username, company.password, {})
            
            if not uid:
                raise models.ValidationError("Error de autenticación: Verifique usuario y contraseña")
            
            # Crear conexión a objetos
            models_proxy = xmlrpc.client.ServerProxy('{}/xmlrpc/2/object'.format(link))
            
            # Contexto para obtener datos en español
            context = {'lang': 'es_GT'}  # Ajusta según tu región
            
            updated_count = 0
            error_count = 0
            products_with_errors = []
            
            for index, product in enumerate(migrated_products):
                try:
                    print(f"\n{'='*60}")
                    print(f"🔄 Procesando producto {index + 1}/{len(migrated_products)}")
                    print(f"📦 Producto actual: {product.name} (ID: {product.id}, Old_ID: {product.old_id})")
                    
                    # Buscar el producto en Odoo 15 por old_id
                    product_v15_data = models_proxy.execute_kw(
                        company.db, uid, company.password,
                        'product.template', 'search_read',
                        [[('id', '=', product.old_id)]],
                        {
                            'fields': [
                                'id', 'name', 'description', 'default_code', 
                                'categ_id', 'uom_id', 'uom_po_id'
                            ],
                            'context': context
                        }
                    )
                    
                    if not product_v15_data:
                        print(f"❌ Producto no encontrado en Odoo 15 (Old_ID: {product.old_id})")
                        error_count += 1
                        products_with_errors.append({
                            'product': product.name,
                            'old_id': product.old_id,
                            'error': 'No encontrado en Odoo 15'
                        })
                        continue
                    
                    product_v15 = product_v15_data[0]
                    print(f"✅ Encontrado en Odoo 15: {product_v15.get('name')}")
                    
                    # Preparar valores para actualizar
                    update_vals = {}
                    
                    # Actualizar nombre si es diferente
                    current_name = product.name
                    new_name = product_v15.get('name', '')
                    if new_name and current_name != new_name:
                        update_vals['name'] = new_name
                        print(f"📝 Actualizando nombre: '{current_name}' → '{new_name}'")
                    
                    # Actualizar descripción
                    current_description = product.description or ''
                    new_description = product_v15.get('description', '') or ''
                    if new_description and current_description != new_description:
                        update_vals['description'] = new_description
                        print(f"📄 Actualizando descripción")
                    
                    # Actualizar código por defecto
                    current_default_code = product.default_code or ''
                    new_default_code = product_v15.get('default_code', '') or ''
                    if new_default_code and current_default_code != new_default_code:
                        update_vals['default_code'] = new_default_code
                        print(f"🏷️ Actualizando código: '{current_default_code}' → '{new_default_code}'")
                    
                    # Actualizar categoría si es necesario
                    if product_v15.get('categ_id'):
                        # Buscar o crear categoría en español
                        categ_name = product_v15['categ_id'][1]
                        categ_id = self._get_or_create_category(categ_name, product_v15['categ_id'][0], models_proxy, company, uid, context)
                        if categ_id and product.categ_id.id != categ_id:
                            update_vals['categ_id'] = categ_id
                            print(f"📂 Actualizando categoría: {categ_name}")
                    
                    # Actualizar UOMs si es necesario
                    if product_v15.get('uom_id'):
                        uom_name = product_v15['uom_id'][1]
                        uom_id = self._get_or_create_uom(uom_name, product_v15['uom_id'][0], models_proxy, company, uid, context)
                        if uom_id and product.uom_id.id != uom_id:
                            update_vals['uom_id'] = uom_id
                            print(f"📏 Actualizando UOM: {uom_name}")
                    
                    if product_v15.get('uom_po_id'):
                        uom_po_name = product_v15['uom_po_id'][1]
                        uom_po_id = self._get_or_create_uom(uom_po_name, product_v15['uom_po_id'][0], models_proxy, company, uid, context)
                        if uom_po_id and product.uom_po_id.id != uom_po_id:
                            update_vals['uom_po_id'] = uom_po_id
                            print(f"📏 Actualizando UOM Compra: {uom_po_name}")
                    
                    # Realizar actualización si hay cambios
                    if update_vals:
                        product.write(update_vals)
                        updated_count += 1
                        print(f"✅ Producto actualizado: {product.name}")
                    else:
                        print(f"ℹ️  No se requieren cambios para: {product.name}")
                    
                    # Commit después de cada producto
                    self.env.cr.commit()
                    
                except Exception as e:
                    error_count += 1
                    products_with_errors.append({
                        'product': product.name,
                        'old_id': product.old_id,
                        'error': str(e)
                    })
                    print(f"❌ Error actualizando producto {product.name}: {str(e)}")
                    self.env.cr.rollback()
                    continue
            
            # Resumen final
            summary = f"""
            📊 Resumen de actualización:
            ✅ Productos actualizados: {updated_count}
            ❌ Errores: {error_count}
            📦 Total procesados: {len(migrated_products)}
            """
            print(summary)
            
            # Mostrar productos con errores
            if products_with_errors:
                print(f"\n🚨 Productos con errores:")
                for error_product in products_with_errors[:10]:  # Mostrar solo primeros 10
                    print(f"   - {error_product['product']} (Old_ID: {error_product['old_id']}): {error_product['error']}")
                if len(products_with_errors) > 10:
                    print(f"   ... y {len(products_with_errors) - 10} más")
            
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': 'Actualización Completada',
                    'message': f'Se actualizaron {updated_count} productos. Errores: {error_count}',
                    'type': 'success' if error_count == 0 else 'warning',
                    'sticky': True,
                }
            }
            
        except Exception as e:
            raise models.ValidationError(f"Error en actualización: {str(e)}")

    def _get_or_create_category(self, category_name, old_id, models_proxy, company, uid, context):
        """Buscar o crear categoría en español"""
        try:
            # Buscar categoría existente por old_id
            existing_category = self.env['product.category'].search([
                ('old_id', '=', old_id)
            ], limit=1)
            
            if existing_category:
                # Verificar si el nombre es diferente y actualizar
                if existing_category.name != category_name:
                    existing_category.write({'name': category_name})
                    print(f"   🔄 Categoría actualizada: {category_name}")
                return existing_category.id
            
            # Buscar por nombre
            existing_by_name = self.env['product.category'].search([
                ('name', '=', category_name)
            ], limit=1)
            
            if existing_by_name:
                # Asignar old_id a la categoría existente
                existing_by_name.write({'old_id': old_id})
                return existing_by_name.id
            
            # Crear nueva categoría
            new_category = self.env['product.category'].create({
                'name': category_name,
                'old_id': old_id,
            })
            print(f"   ✅ Categoría creada: {category_name}")
            return new_category.id
            
        except Exception as e:
            print(f"   ❌ Error con categoría {category_name}: {str(e)}")
            return False

    def _get_or_create_uom(self, uom_name, old_id, models_proxy, company, uid, context):
        """Buscar o crear UOM en español"""
        try:
            # Buscar UOM existente por old_id
            existing_uom = self.env['uom.uom'].search([
                ('old_id', '=', old_id)
            ], limit=1)
            
            if existing_uom:
                # Verificar si el nombre es diferente y actualizar
                if existing_uom.name != uom_name:
                    existing_uom.write({'name': uom_name})
                    print(f"   🔄 UOM actualizada: {uom_name}")
                return existing_uom.id
            
            # Buscar por nombre
            existing_by_name = self.env['uom.uom'].search([
                ('name', '=', uom_name)
            ], limit=1)
            
            if existing_by_name:
                # Asignar old_id a la UOM existente
                existing_by_name.write({'old_id': old_id})
                return existing_by_name.id
            
            # Obtener datos completos de la UOM desde Odoo 15
            uom_data = models_proxy.execute_kw(
                company.db, uid, company.password,
                'uom.uom', 'search_read',
                [[('id', '=', old_id)]],
                {
                    'fields': ['category_id', 'uom_type', 'factor', 'rounding'],
                    'context': context
                }
            )
            
            if uom_data:
                uom_info = uom_data[0]
                # Buscar o crear categoría de UOM
                if uom_info.get('category_id'):
                    categ_name = uom_info['category_id'][1]
                    uom_category = self.env['uom.category'].search([
                        ('name', '=', categ_name)
                    ], limit=1)
                    
                    if not uom_category:
                        uom_category = self.env['uom.category'].create({
                            'name': categ_name
                        })
                
                # Crear nueva UOM
                new_uom = self.env['uom.uom'].create({
                    'name': uom_name,
                    'category_id': uom_category.id if uom_category else self.env.ref('uom.product_uom_categ_unit').id,
                    'uom_type': uom_info.get('uom_type', 'reference'),
                    'factor': uom_info.get('factor', 1.0),
                    'rounding': uom_info.get('rounding', 0.01),
                    'old_id': old_id,
                })
                print(f"   ✅ UOM creada: {uom_name}")
                return new_uom.id
            
            return False
            
        except Exception as e:
            print(f"   ❌ Error con UOM {uom_name}: {str(e)}")
            return False